from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from catalog_intel.export_report import write_report
from catalog_intel.ingest import read_table
from catalog_intel.mapping import Mapping, RetailMapping, load_mapping
from catalog_intel.model import CatalogError
from catalog_intel.normalize import normalize
from catalog_intel.store import RetailSettings, Store
from catalog_intel.workflow import load_results

EXAMPLES = Path(__file__).parent.parent / "examples"
CATALOGS = [EXAMPLES / "northwind_2026-01.csv", EXAMPLES / "northwind_2026-02.xlsx"]


def results_for(tmp_path, catalogs, mapping=None, retail=EXAMPLES / "retail_prices.csv"):
    mapping = mapping or load_mapping(EXAMPLES / "mapping.json")
    with Store(tmp_path / "a.db") as store:
        supplier = store.add_supplier("northwind", "Northwind Home")
        for path in catalogs:
            table = read_table(path, mapping)
            catalog = normalize(table, mapping)
            store.add_snapshot(supplier, path.name, table.sha256, mapping, catalog)
        if retail:
            columns = load_mapping(EXAMPLES / "retail_mapping.json", RetailMapping)
            settings = RetailSettings(columns, str(retail), Decimal("0.4"))
            store.save_retail_settings(supplier, settings)
        return load_results(store, supplier)


def all_skus(results):
    return [p.sku for p in results.comparison.changes]


def read_products(path):
    """Products as {sku: {heading: cell}}."""
    sheet = openpyxl.load_workbook(path)["Products"]
    header, *rows = sheet.iter_rows()
    headings = [c.value for c in header]
    return {row[0].value: dict(zip(headings, row, strict=True)) for row in rows}


def test_full_report(tmp_path):
    results = results_for(tmp_path, CATALOGS)
    path = tmp_path / "report.xlsx"
    write_report(path, results, all_skus(results), "All products")
    products = read_products(path)
    assert list(products) == all_skus(results)

    mug = {k: c.value for k, c in products["00101"].items()}
    assert mug == {
        "SKU": "00101",
        "Product": "Stoneware Mug",
        "Change": "Cost up",
        "Needs attention": "Fell below target margin; Cost up 10%",
        "Old cost": 4.5,
        "New cost": 4.95,
        "Cost difference": 0.45,
        "Cost change": 0.1,
        "Your price": 8,
        "Old gross profit": 3.5,
        "Gross profit": 3.05,
        "Old gross margin": 0.4375,
        "Gross margin": 0.38125,
        "Margin check": "Below target",
        "Lowest price for target": 8.25,
        "Raise price by": 0.25,
        "Details changed": None,
        "Notes": None,
    }
    assert products["00101"]["New cost"].number_format == "#,##0.00"
    assert products["00101"]["Gross margin"].number_format == "0.00%"
    assert "Glass Carafe to Glass Carafe 1L" in products["GL-200"]["Details changed"].value
    assert "may not be discontinued" in products["00104"]["Notes"].value

    book = openpyxl.load_workbook(path)
    summary = {row[0]: row[1] for row in book["Summary"].values}
    assert summary["Products in this report"] == "11 of 11. Showing: All products"
    assert (summary["Cost up"], summary["All below target"]) == (2, 3)
    assert summary["Target gross margin"] == 0.4
    assert "not net profit" in summary["Not included"]
    problems = list(book["Problems"].values)[1:]
    assert len(problems) == 6
    assert ("northwind_2026-02.xlsx", 10, "Error", "The SKU is empty.") in problems


def test_unknown_values_are_empty_not_zero(tmp_path):
    results = results_for(tmp_path, CATALOGS)
    write_report(tmp_path / "r.xlsx", results, all_skus(results), "All products")
    for sku, status in (("GL-201", "Needs review"), ("GL-202", "Unknown"), ("00105", "Unknown")):
        row = read_products(tmp_path / "r.xlsx")[sku]
        assert row["Margin check"].value == status
        assert row["Gross profit"].value is None and row["Gross margin"].value is None
        assert row["Notes"].value


def test_attention_sheet_lists_the_most_urgent_first(tmp_path):
    results = results_for(tmp_path, CATALOGS)
    path = tmp_path / "r.xlsx"
    write_report(path, results, all_skus(results), "All products")
    book = openpyxl.load_workbook(path)
    header, *rows = book["Needs attention"].values
    assert {r[0]: r[2] for r in rows} == {
        "CN-310": "Sells below cost",
        "00101": "Fell below target margin; Cost up 10%",
        "00103": "Below target margin",
        "00104": "You sell it, but it is not in the latest file",
        "CN-311": "You sell it, but it is not in the latest file",
        "GL-201": "Check: appears 2 times in the latest catalog",
        "GL-202": "Check: has no usable cost in the latest catalog",
    }
    assert [r[0] for r in rows][:3] == ["CN-310", "00101", "00103"]
    assert dict(zip(header, rows[0], strict=True))["Raise price by"] == 3.84
    summary = {r[0]: r[1] for r in book["Summary"].values}
    assert summary["Total"] == 7
    assert results.comparison.new.source_sha256 in summary["Latest catalog"]
    assert "1 for products that are in neither catalog" in summary["Your prices"]

    write_report(path, results, ["00105"], "Search")
    rows = list(openpyxl.load_workbook(path)["Needs attention"].values)
    assert rows[1][0] == "None of the exported products needs attention."


def test_only_chosen_products_in_the_given_order(tmp_path):
    results = results_for(tmp_path, CATALOGS)
    path = tmp_path / "r.xlsx"
    write_report(path, results, ["TX-400", "00101"], "Cost up")
    assert list(read_products(path)) == ["TX-400", "00101"]
    summary = {r[0]: r[1] for r in openpyxl.load_workbook(path)["Summary"].values}
    assert summary["Products in this report"] == "2 of 11. Showing: Cost up"
    assert summary["Not in latest file"] == 2  # counts still cover everything
    with pytest.raises(CatalogError, match="no products to export"):
        write_report(tmp_path / "none.xlsx", results, [], "Search")


def test_columns_without_meaning_are_left_out(tmp_path):
    results = results_for(tmp_path, CATALOGS[:1], retail=None)
    path = tmp_path / "r.xlsx"
    write_report(path, results, all_skus(results), "All products")
    assert list(read_products(path)["00101"]) == [
        "SKU",
        "Product",
        "Needs attention",
        "New cost",
        "Notes",
    ]
    summary = {r[0]: r[1] for r in openpyxl.load_workbook(path)["Summary"].values}
    assert "first catalog" in summary["Compared with"] and "Cost up" not in summary


def test_supplier_text_stays_text(tmp_path, write_csv, mapping):
    source = write_csv(
        "SKU,Name,Cost\n"
        '00123,"=HYPERLINK(""http://bad.example"",""Click"")",0.1234\n'
        "=1+1,+cmd,2\n"
        "-5,#N/A name,1000\n"
        "1E5,bad\x01char,3\n"
    )
    results = results_for(tmp_path, [source], mapping, retail=None)
    path = tmp_path / "r.xlsx"
    write_report(path, results, all_skus(results), "=2+2")
    products = read_products(path)
    assert set(products) == {"00123", "=1+1", "-5", "1E5"}
    book = openpyxl.load_workbook(path)
    kinds = {c.data_type for sheet in book for row in sheet.iter_rows() for c in row}
    assert "f" not in kinds and "e" not in kinds
    assert products["=1+1"]["SKU"].quotePrefix
    assert products["1E5"]["Product"].value == "bad\ufffdchar"
    assert products["00123"]["New cost"].number_format == "#,##0.0000"
    # Leading zeros survive a round trip through the application's own importer.
    again = Mapping(fields={"sku": "SKU", "cost": "New cost"}, currency="USD", sheet="Products")
    records = normalize(read_table(path, again), again).records
    assert ("00123", Decimal("0.1234")) in {(r.sku, r.cost) for r in records}


def test_source_files_are_never_replaced(tmp_path):
    copies = []
    for source in CATALOGS:
        copy = tmp_path / source.name
        copy.write_bytes(source.read_bytes())
        copies.append(copy)
    results = results_for(tmp_path, copies)
    before = copies[1].read_bytes()
    with pytest.raises(CatalogError, match="one of the files this report was made from"):
        write_report(copies[1], results, all_skus(results), "All products")
    assert copies[1].read_bytes() == before

    # A price file that was edited since is recognized by its location.
    prices = tmp_path / "prices.xlsx"
    prices.write_bytes(b"edited")
    with pytest.raises(CatalogError, match="not replaced"):
        write_report(prices, results, all_skus(results), "All products", [prices])
    assert prices.read_bytes() == b"edited"
    with pytest.raises(CatalogError, match="ending in .xlsx"):
        write_report(copies[0], results, all_skus(results), "All products")


def test_open_or_unwritable_file(tmp_path, monkeypatch):
    results = results_for(tmp_path, CATALOGS)
    path = tmp_path / "r.xlsx"
    write_report(path, results, ["00101"], "First")
    before = path.read_bytes()

    def locked(self, target):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(CatalogError, match="open in Excel, close it"):
        write_report(path, results, ["00102"], "Second")
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*.partial"))
    with pytest.raises(CatalogError, match="Could not write"):
        write_report(tmp_path / "missing" / "r.xlsx", results, ["00101"], "Third")
