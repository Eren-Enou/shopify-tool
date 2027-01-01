"""Whole workflows of different merchants, from their files to the exported report.

Every catalog is made up here, and what each test expects follows from how it was made. This shows
that the application handles such situations. It does not show that real files look like this.
"""

import csv
import hashlib
from decimal import Decimal as D

import openpyxl
import pytest

from catalog_intel.describe import attention, cautions
from catalog_intel.export_report import write_report
from catalog_intel.gui.table import build_filters, build_rows
from catalog_intel.ingest import read_table
from catalog_intel.mapping import Mapping, RetailMapping
from catalog_intel.model import CatalogError
from catalog_intel.normalize import normalize
from catalog_intel.shopify import price_columns
from catalog_intel.store import RetailSettings, Store
from catalog_intel.workflow import import_warnings, load_results

COLUMNS = Mapping({"sku": "Item", "cost": "Net", "name": "Name"}, "USD")
PRICES = RetailMapping({"sku": "SKU", "retail_price": "Price"}, "USD")
SHOPIFY = ["Title", "URL handle", "Vendor", "SKU", "Option1 name", "Option1 value", "Price"]


class Shop:
    def __init__(self, folder):
        self.folder, self.store, self.hashes = folder, Store(folder / "shop.db"), {}

    def file(self, name, header, rows):
        path = self.folder / name
        if path.suffix == ".csv":
            with path.open("w", newline="", encoding="utf-8") as file:
                csv.writer(file).writerows([header, *rows])
        else:
            book = openpyxl.Workbook(write_only=True)
            sheet = book.create_sheet("Prices")
            for row in (header, *rows):
                sheet.append(row)
            book.save(path)
        self.hashes[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        return path

    def deliver(self, supplier, name, rows, header=("Item", "Name", "Net"), mapping=None):
        """Import a price list as the application does. Returns the warnings shown before."""
        path = self.file(name, header, rows)
        mapping = mapping or self.store.profile(supplier) or COLUMNS
        table = read_table(path, mapping)
        catalog = normalize(table, mapping)
        warnings = import_warnings(self.store, supplier, table.sha256, mapping, catalog)
        self.store.add_snapshot(supplier, name, table.sha256, mapping, catalog)
        self.store.save_profile(supplier, mapping)
        return warnings

    def price(self, supplier, path, mapping=PRICES, target="0.4"):
        self.store.save_retail_settings(supplier, RetailSettings(mapping, str(path), D(target)))

    def results(self, supplier):
        self.latest = load_results(self.store, supplier)
        assert self.latest.retail_problem is None
        margins = {}
        if self.latest.report:
            margins = {m.product.sku: m for m in self.latest.report.products}
        self.margins = margins
        self.products = {p.sku: p for p in self.latest.comparison.changes}
        self.attention = {
            sku: [text for _, text in reasons]
            for sku, p in self.products.items()
            if (reasons := attention(p, margins.get(sku)))
        }
        self.cautions = " ".join(cautions(self.latest.comparison, self.latest.report))
        return self.latest

    def report(self, skus=None):
        """Export as the application does, and read the workbook back."""
        path = self.folder / "report.xlsx"
        write_report(path, self.latest, skus or list(self.products), "All products")
        book = openpyxl.load_workbook(path)
        sheets = {s.title: [list(r) for r in s.iter_rows(values_only=True)] for s in book}
        for source, before in self.hashes.items():
            assert hashlib.sha256(source.read_bytes()).hexdigest() == before
        head, *rows = sheets["Products"]
        sheets["by_sku"] = {row[0]: dict(zip(head, row, strict=True)) for row in rows}
        sheets["summary_text"] = " ".join(str(v) for row in sheets["Summary"] for v in row if v)
        return sheets


@pytest.fixture
def shop(tmp_path):
    shop = Shop(tmp_path)
    yield shop
    shop.store.close()


def goods(prefix, numbers, cost="10.00"):
    return [(f"{prefix}{i:04}", f"Product {i}", cost) for i in numbers]


def test_small_retailer_with_large_cost_increases(shop):
    """300 products at 10.00, sold at 20.00 (50%). At a 40% target the limit is a cost of 12.00."""
    a = shop.store.add_supplier("a", "Alder Goods")
    new_cost = {0: "12.00", 1: "12.01", 2: "20.00", 3: "20.01", 4: "9.50", 5: "11.00", 6: "10.99"}
    assert shop.deliver(a, "2026-09.csv", goods("AG", range(300))) == []
    rows = [(s, n, new_cost.get(i, c)) for i, (s, n, c) in enumerate(goods("AG", range(300)))]
    assert shop.deliver(a, "2026-12.xlsx", rows) == []
    shop.price(a, shop.file("prices.csv", ["SKU", "Price"], [(r[0], "20.00") for r in rows]))
    shop.results(a)
    assert shop.cautions == ""
    assert shop.attention == {
        "AG0000": ["Cost up 20%"],  # exactly on target, so not below it
        "AG0001": ["Fell below target margin", "Cost up 20%"],
        "AG0002": ["Fell below target margin", "Cost up 100%"],  # no profit, but no loss
        "AG0003": ["Sells below cost", "Cost up 100%"],
        "AG0005": ["Cost up 10%"],
    }
    assert shop.margins["AG0001"].minimum_retail_price == D("20.02")  # 12.01 / 0.6 = 20.0166...
    report = shop.report()
    assert [row[0] for row in report["Needs attention"][1:]] == [
        "AG0003",
        "AG0002",
        "AG0001",
        "AG0000",
        "AG0005",
    ]
    assert report["by_sku"]["AG0003"]["Raise price by"] == pytest.approx(13.35)
    assert "Before you rely on this report" not in report["summary_text"]


def test_a_partial_delivery_does_not_cry_wolf(shop):
    a = shop.store.add_supplier("a", "Alder Goods")
    full = goods("AG", range(300))
    shop.deliver(a, "full.csv", full)
    shop.price(a, shop.file("prices.csv", ["SKU", "Price"], [(r[0], "20.00") for r in full]))
    part = [(s, n, "13.00" if i < 5 else c) for i, (s, n, c) in enumerate(full[:50])]
    warnings = shop.deliver(a, "only-changes.csv", part)
    assert len(warnings) == 1 and warnings[0].startswith("250 of the 300 products in the last")
    shop.results(a)
    assert set(shop.attention) == {f"AG{i:04}" for i in range(5)}
    assert "250 of 300 earlier products are not in it" in shop.cautions
    assert "may be incomplete" in shop.report()["summary_text"]
    assert "may be incomplete" in shop.report()["by_sku"]["AG0299"]["Notes"]

    # The next full list hides 250 increases as "new" products, which has to be said.
    shop.deliver(a, "full-again.csv", [(s, n, "15.00") for s, n, _ in full])
    shop.results(a)
    assert shop.latest.comparison.counts()["new"] == 250
    assert "250 of 300 products are not in it" in shop.cautions
    # Archiving the partial file, as the note suggests by asking for an older one, solves it.
    shop.store.archive_snapshot(2)
    shop.results(a)
    assert shop.latest.comparison.counts()["cost_increase"] == 300 and shop.cautions == ""


def test_an_unnoticed_gap_is_still_not_called_discontinued(shop):
    """Below the threshold there is no general warning, so each product has to be asked about."""
    a = shop.store.add_supplier("a", "Alder Goods")
    full = goods("AG", range(100))
    shop.deliver(a, "full.csv", full)
    assert shop.deliver(a, "less.csv", full[:90]) == []
    shop.price(a, shop.file("prices.csv", ["SKU", "Price"], [(r[0], "20.00") for r in full[:95]]))
    shop.results(a)
    expected = "You sell it, but it is not in the latest file"
    assert shop.attention == {f"AG{i:04}": [expected] for i in range(90, 95)}
    assert "may not be discontinued" in shop.report()["by_sku"]["AG0099"]["Notes"]


def shopify_file(shop, products):
    """products: (vendor, handle, [(sku, option, price), ...]) as Shopify writes them."""
    rows = []
    for vendor, handle, variants in products:
        for number, (sku, option, price) in enumerate(variants):
            first = number == 0
            rows.append(
                [handle.title() if first else "", handle, vendor if first else "", sku]
                + ["Size" if first else "", option, price]
            )
        rows.append(["", handle, "", "", "", "", ""])  # a second picture
    return shop.file("shopify.csv", SHOPIFY, rows)


def test_suppliers_with_overlapping_skus(shop):
    """SKU 1001 is a 40.00 lamp from one supplier and a 3.00 hook from another."""
    a = shop.store.add_supplier("a", "Alder Lighting")
    b = shop.store.add_supplier("b", "Birch Hardware")
    c = shop.store.add_supplier("c", "Cedar Paper")
    shop.deliver(a, "a.csv", [("1001", "Lamp", "40.00"), ("1002", "Shade", "10.00")])
    shop.deliver(b, "b.csv", [("1001", "Hook", "3.00"), ("2002", "Rail", "5.00")])
    shop.deliver(c, "c.csv", [("1002", "Cards", "1.00")])
    # The shop sells the hook and the shade, but not the lamp.
    path = shopify_file(
        shop,
        [
            ("Birch", "hook", [("1001", "One", "9.00"), ("2002", "Rail", "12.00")]),
            ("Alder", "shade", [("1002", "One", "30.00")]),
        ],
    )
    columns = price_columns(SHOPIFY)
    shop.price(a, path, RetailMapping(columns, "USD"))
    shop.results(a)
    # The hook's price against the lamp's cost would have been a loss of 31.00.
    lamp = shop.margins["1001"]
    assert (lamp.status, lamp.retail_price, lamp.current_margin) == ("needs_review", None, None)
    assert "Birch Hardware has a product with this SKU too" in shop.attention["1001"][0]
    assert "1 SKU also belongs to another supplier" in shop.cautions
    # Nothing suggests that the file covers Cedar Paper, so the shade is not questioned.
    assert shop.margins["1002"].current_profit == 20
    assert shop.report()["by_sku"]["1001"]["Your price"] is None

    # Choosing the vendor settles it for both suppliers.
    shop.price(a, path, RetailMapping(columns, "USD", vendor="Alder"))
    shop.results(a)
    assert shop.attention == {} and shop.cautions == ""
    assert shop.margins["1001"].reasons == ("there is no retail price for this SKU",)
    summary = shop.report()["summary_text"]
    assert "only the vendor Alder, 2 rows of other vendors not used" in summary
    shop.price(b, path, RetailMapping(columns, "USD", vendor="Birch"))
    shop.results(b)
    assert shop.margins["1001"].retail_price == 9 and shop.attention == {}


def test_separate_price_files_are_not_questioned(shop):
    a, b = shop.store.add_supplier("a", "Alder"), shop.store.add_supplier("b", "Birch")
    shop.deliver(a, "a.csv", [("1001", "Lamp", "40.00"), ("1002", "Shade", "10.00")])
    shop.deliver(b, "b.csv", [("1001", "Hook", "3.00"), ("2002", "Rail", "5.00")])
    shop.price(a, shop.file("alder.csv", ["SKU", "Price"], [("1001", "90"), ("1002", "30")]))
    shop.price(b, shop.file("birch.csv", ["SKU", "Price"], [("1001", "9"), ("2002", "12")]))
    shop.results(a)
    assert shop.margins["1001"].retail_price == 90 and shop.attention == {}
    # One file for both without a vendor cannot tell them apart, whatever it contains.
    shop.price(b, shop.folder / "alder.csv")
    shop.results(a)
    assert shop.margins["1001"].retail_price is None


def test_shopify_variants_duplicates_and_missing_prices(shop):
    a = shop.store.add_supplier("a", "Alder")
    shop.deliver(a, "a.xlsx", [(s, s, 10) for s in ("S-1", "M-1", "L-1", "DUP", "NOPRICE", "FREE")])
    path = shopify_file(
        shop,
        [
            ("Alder", "shirt", [("S-1", "S", "20.00"), ("M-1", "M", "15.00"), ("l-1", "L", "9")]),
            ("Alder", "twice", [("DUP", "A", "20.00"), ("DUP", "B", "30.00")]),
            ("Alder", "odd", [("NOPRICE", "A", ""), ("FREE", "B", "0.00"), ("", "C", "5.00")]),
        ],
    )
    shop.price(a, path, RetailMapping(price_columns(SHOPIFY), "USD"))
    shop.results(a)
    figures = {sku: (m.status.value, m.retail_price) for sku, m in shop.margins.items()}
    assert figures == {
        "S-1": ("on_target", D("20.00")),
        "M-1": ("below_target", D("15.00")),
        "L-1": ("unknown", None),  # 'l-1' is only pointed out
        "DUP": ("needs_review", None),
        "NOPRICE": ("unknown", None),
        "FREE": ("unknown", None),
    }
    assert "similar SKU found: l-1" in shop.margins["L-1"].reasons[0]
    report = shop.report()
    assert report["by_sku"]["NOPRICE"]["Gross margin"] is None
    assert [row[3] for row in report["Problems"][1:]].count("The SKU is empty.") == 1


def test_supplier_changes_the_layout(shop):
    a = shop.store.add_supplier("a", "Alder")
    rows = goods("AG", range(40))
    shop.deliver(a, "old.csv", rows)
    # New names, another order and a title row: the saved columns no longer fit, and must not guess.
    title, header = ["Alder price list", "", ""], ("Unit price", "Article", "Text")
    path = shop.file("new.xlsx", title, [header, *((12, s, n) for s, n, _ in rows)])
    saved = shop.store.profile(a)
    with pytest.raises(CatalogError, match="'Item' \\(for sku\\) was not found"):
        saved.resolve(read_table(path, saved).headers)
    changed = Mapping({"sku": "Article", "cost": "Unit price", "name": "Text"}, "USD", header_row=2)
    table = read_table(path, changed)
    shop.store.add_snapshot(a, "new.xlsx", table.sha256, changed, normalize(table, changed))
    shop.results(a)
    assert shop.latest.comparison.counts()["cost_increase"] == 40 and shop.cautions == ""

    # The same column name now holds the price of a case of 12.
    shop.store.save_profile(a, COLUMNS)
    warnings = shop.deliver(a, "cases.csv", [(s, n, "144.00") for s, n, _ in rows])
    assert "The cost of 40 products at least doubled or halved" in warnings[0]


def test_skus_that_lost_their_zeros_are_not_matched_or_forgotten(shop):
    a = shop.store.add_supplier("a", "Alder")
    shop.deliver(a, "old.csv", [(f"00{i}", "x", "10.00") for i in range(100, 140)])
    warnings = shop.deliver(a, "new.xlsx", [(i, "x", 12) for i in range(100, 140)])
    assert "Only 0 of the 40 SKUs" in warnings[0]
    shop.results(a)
    counts = shop.latest.comparison.counts()
    assert (counts["new"], counts["missing"], counts["cost_increase"]) == (40, 40, 0)
    assert "The two files have few products in common" in shop.cautions
    assert shop.attention["100"] == ["Check: may be the same product as missing SKU 00100"]


def test_large_catalog_from_file_to_report(shop):
    """10,000 products. Every seventh cost rises, every fiftieth product is gone, some are new."""
    a = shop.store.add_supplier("a", "Alder")
    total = 10_000
    shop.deliver(a, "old.xlsx", [(f"{i:06}", f"Product {i}", 10) for i in range(total)])
    left = [i for i in range(total) if i % 50]
    rows = [(f"{i:06}", f"Product {i}", 14 if i % 7 == 0 else 10) for i in left]
    rows += [(f"N{i}", "New", 5) for i in range(200)]
    assert shop.deliver(a, "new.xlsx", rows) == []
    prices = [(f"{i:06}", "20.00") for i in range(0, total, 2)]
    shop.price(a, shop.file("prices.csv", ["SKU", "Price"], prices))
    shop.results(a)
    raised = {i for i in left if i % 7 == 0}
    counts = shop.latest.comparison.counts()
    assert (counts["new"], counts["missing"]) == (200, total // 50)
    assert counts["cost_increase"] == len(raised)
    below = {f"{i:06}" for i in raised if i % 2 == 0}
    groups = shop.latest.report.groups()
    assert {m.product.sku for m in groups["newly_below_target"]} == below
    # Only what the shop sells: every second product, and all of those that are gone.
    assert len(shop.attention) == len(below) + total // 50
    rows = build_rows(shop.latest)
    changes, _ = build_filters(rows, shop.latest)
    assert next(f.count for f in changes if f.key == "attention") == len(shop.attention)
    report = shop.report(sorted(below))
    assert set(report["by_sku"]) == below
    lowest = {round(row["Lowest price for target"], 2) for row in report["by_sku"].values()}
    assert lowest == {23.34}
