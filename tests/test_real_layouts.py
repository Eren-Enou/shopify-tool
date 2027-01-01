"""Layouts found in price lists that suppliers publish, rebuilt here with made-up products."""

from dataclasses import replace
from decimal import Decimal as D
from fractions import Fraction

import pytest

from catalog_intel.describe import attention, cautions
from catalog_intel.ingest import read_table
from catalog_intel.mapping import Mapping, RetailMapping
from catalog_intel.normalize import normalize
from catalog_intel.pricing import minimum_retail_price
from catalog_intel.store import RetailSettings, Store
from catalog_intel.workflow import import_warnings, load_results

CASES = Mapping({"sku": "Code", "cost": "Case price", "units": "Case size"}, "GBP")


@pytest.fixture
def shop(tmp_path, write_xlsx):
    class Shop:
        store = Store(tmp_path / "shop.db")
        supplier = store.add_supplier("a", "Alder")

        def deliver(self, name, rows, mapping):
            table = read_table(write_xlsx(rows, name), mapping)
            catalog = normalize(table, mapping)
            warnings = import_warnings(self.store, self.supplier, table.sha256, mapping, catalog)
            self.store.add_snapshot(self.supplier, name, table.sha256, mapping, catalog)
            return catalog, warnings

        def sells(self, prices, currency="GBP"):
            path = write_xlsx([["SKU", "Price"], *prices], "prices.xlsx")
            mapping = RetailMapping({"sku": "SKU", "retail_price": "Price"}, currency)
            settings = RetailSettings(mapping, str(path), D("0.3"))
            self.store.save_retail_settings(self.supplier, settings)

        def results(self):
            found = load_results(self.store, self.supplier)
            assert found.retail_problem is None
            return found

    shop = Shop()
    yield shop
    shop.store.close()


def codes(catalog):
    return [(i.row_number, i.code.value) for i in catalog.issues]


def test_a_case_price_becomes_the_cost_of_one_unit(shop):
    rows = [
        ["Code", "Case price", "Case size"],
        ["SIX", 15.55, 6],
        ["ONE", 10.8, 1],
        ["THREE", 10, 3],
        ["SACK", 86, None],
        ["ODD", 17.28, "2 each"],
        ["NONE", 5, 0],
        ["NO-COST", None, 6],
    ]
    catalog, _ = shop.deliver("a.xlsx", rows, CASES)
    assert [r.cost for r in catalog.records] == [
        *(D("2.591667"), D("10.8"), D("3.333333")),
        *(None, None, None, None),
    ]
    # Without a usable number of units the cost is unknown. It is not taken for a unit price.
    assert codes(catalog) == [
        *((5, "invalid_units"), (6, "invalid_units"), (7, "invalid_units")),
        (8, "invalid_cost"),
    ]
    assert "'2 each'" in catalog.issues[1].message
    assert catalog.records[0].raw == ("SIX", "15.55", "6")  # what the supplier wrote is kept


def test_rounding_a_unit_cost_does_not_change_the_suggested_price():
    for cents in range(1, 4000, 37):
        for units in (3, 6, 7, 12, 24):
            exact = Fraction(cents, 100 * units)
            kept = (D(cents) / 100 / units).quantize(D("0.000001"))
            for target in ("0.3", "0.375", "0.4", "0.3333", "0.55"):
                wanted = exact / (1 - Fraction(target)) * 100
                lowest = -(-wanted.numerator // wanted.denominator)
                assert minimum_retail_price(kept, D(target), "GBP") == D(lowest) / 100


def test_case_prices_taken_for_unit_prices_are_noticed(shop):
    rows = [["Code", "Case price", "Case size"], *([f"P{i}", 12, 6] for i in range(8))]
    wrong = replace(CASES, fields={"sku": "Code", "cost": "Case price"})
    shop.deliver("a.xlsx", rows, wrong)
    shop.sells([[f"P{i}", 3.5] for i in range(8)])
    results = shop.results()
    assert (
        "8 of 8 products seem to be sold below cost"
        in cautions(results.comparison, results.report)[0]
    )
    # Importing the same file with the units is possible, and the mixture is pointed out.
    _, warnings = shop.deliver("a.xlsx", rows, CASES)
    assert any("Units per case were used for only one" in w for w in warnings)
    results = shop.results()
    (caution,) = cautions(results.comparison, results.report)
    assert "only one of the two files" in caution
    assert not results.report.groups()["negative_profit"]


def test_a_new_price_column_beside_the_old_one_is_pointed_out(shop):
    """Otherwise the saved mapping would read last season's prices and show no changes at all."""
    mapping = Mapping({"sku": "SKU", "cost": "Sept 1 Price"}, "USD")
    old = [["SKU", "Sept 1 Price", "Status"], *([f"A{i}", 10, "current"] for i in range(9))]
    shop.deliver("sept.xlsx", old, mapping)
    new = [
        ["SKU", "Sept 1 Price", "Nov 3 Price", "Status", "Remark"],
        *([f"A{i}", 10, 12, "current", "new pack"] for i in range(9)),
    ]
    _, warnings = shop.deliver("nov.xlsx", new, mapping)
    assert len(warnings) == 1
    assert "a new column with numbers: 'Nov 3 Price'" in warnings[0]
    assert "still read from 'Sept 1 Price'" in warnings[0]
    # Nothing is said once the new column was chosen, or when the columns stay the same.
    chosen = replace(mapping, fields={"sku": "SKU", "cost": "Nov 3 Price"})
    assert shop.deliver("nov.xlsx", new, chosen)[1] == []
    assert shop.deliver("dec.xlsx", [*new, ["B1", 1, 1, "", ""]], chosen)[1] == []


def test_a_stray_cell_does_not_cost_the_row_its_price(shop, write_csv):
    mapping = Mapping({"sku": "SKU", "cost": "Price"}, "USD")
    rows = [["SKU", "Price"], ["A", 1], ["B", 2, "19"], ["C", 3, None, "see note"]]
    catalog, _ = shop.deliver("a.xlsx", rows, mapping)
    assert [r.cost for r in catalog.records] == [1, 2, 3]
    assert codes(catalog) == [(None, "row_shape")]
    assert "2 rows, the first on row 3" in catalog.issues[0].message
    # In a text file an extra value can mean that the others have moved. That stays an error.
    path = write_csv("SKU,Price\nA,1\nB,2,19\n")
    assert [r.cost for r in normalize(read_table(path, mapping), mapping).records] == [1, None]


def test_numbers_as_skus_are_reported_once(shop):
    mapping = Mapping({"sku": "SKU", "cost": "Price"}, "USD")
    rows = [["SKU", "Price"], *([441200 + i, 5] for i in range(300)), [441999, None]]
    catalog, _ = shop.deliver("a.xlsx", rows, mapping)
    assert codes(catalog) == [(None, "numeric_sku"), (302, "invalid_cost")]
    assert "301 rows, the first on row 2" in catalog.issues[0].message


def test_only_products_the_shop_sells_need_attention(shop):
    """Supplier lists can have thousands of products that a shop does not carry."""
    mapping = Mapping({"sku": "SKU", "cost": "Price"}, "USD")
    names = [f"A{i}" for i in range(20)]
    shop.deliver("1.xlsx", [["SKU", "Price"], *([n, 10] for n in names), ["007", 9]], mapping)
    later = [*([n, 15] for n in names[:18]), [names[18], "ASK US"], ["007", 9]]
    shop.deliver("2.xlsx", [["SKU", "Price"], *later], mapping)

    def flagged():
        results = shop.results()
        margins = results.report.products if results.report else [None] * 99
        pairs = zip(results.comparison.changes, margins, strict=False)
        return {p.sku: attention(p, m)[0][1] for p, m in pairs if attention(p, m)}

    assert len(flagged()) == 19  # without prices, every rise and every problem counts
    shop.sells([["A1", 30], ["A18", 30], ["A19", 30], ["7", 20]], "USD")
    assert flagged() == {
        "A1": "Cost up 50%",
        "A18": "Check: has no usable cost in the latest catalog",
        "A19": "You sell it, but it is not in the latest file",
        "007": "Check: your price file has the similar SKU 7",  # probably sold
    }
