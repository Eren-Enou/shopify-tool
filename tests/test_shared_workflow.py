from decimal import Decimal
from pathlib import Path

import pytest

from catalog_intel.ingest import read_table
from catalog_intel.mapping import FileLayout, RetailMapping, load_mapping
from catalog_intel.model import CatalogError
from catalog_intel.normalize import normalize
from catalog_intel.store import RetailSettings, Store
from catalog_intel.workflow import load_comparison, load_results, preview_file

EXAMPLES = Path(__file__).parent.parent / "examples"
CATALOGS = [EXAMPLES / "northwind_2026-01.csv", EXAMPLES / "northwind_2026-02.xlsx"]


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "a.db") as store:
        store.add_supplier("northwind", "Northwind")
        yield store


def add(store, path):
    mapping = load_mapping(EXAMPLES / "mapping.json")
    table = read_table(path, mapping)
    supplier = store.supplier("northwind")
    store.add_snapshot(supplier, path.name, table.sha256, mapping, normalize(table, mapping))
    return supplier


def retail_settings(path=EXAMPLES / "retail_prices.csv"):
    mapping = load_mapping(EXAMPLES / "retail_mapping.json", RetailMapping)
    return RetailSettings(mapping, str(path), Decimal("0.4"))


def test_first_catalog_has_margins_but_no_changes(store):
    supplier = add(store, CATALOGS[0])
    store.save_retail_settings(supplier, retail_settings())
    results = load_results(store, supplier)
    counts = results.comparison.counts()
    assert counts.pop("no_history") == 10 and not any(counts.values())
    assert results.comparison.to_dict()["old_snapshot"] is None
    mug = results.report.products[0]
    assert (mug.current_margin, mug.previous_margin) == (Decimal("0.4375"), None)
    assert (mug.status, mug.trend, mug.newly_below_target) == ("on_target", "unknown", False)


def test_last_two_catalogs_are_the_default(store):
    with pytest.raises(CatalogError, match="no imported catalogs"):
        load_comparison(store, store.supplier("northwind"))
    supplier = [add(store, p) for p in CATALOGS][0]
    comparison = load_comparison(store, supplier)
    assert (comparison.old.id, comparison.new.id) == (1, 2)
    assert load_comparison(store, supplier, None, 2).old is None


def test_unusable_retail_file_still_shows_the_comparison(store):
    supplier = [add(store, p) for p in CATALOGS][0]
    store.save_retail_settings(supplier, retail_settings("C:/gone/prices.csv"))
    results = load_results(store, supplier)
    assert results.report is None and "Could not read" in results.retail_problem
    assert results.comparison.counts()["cost_increase"] == 2
    assert len(results.catalog_issues) == 4


def test_preview(write_xlsx, write_csv):
    rows = [["SKU", "Cost"], ["1", 2]]
    path = write_xlsx(rows, extra_sheets={"Old": rows, "Empty": []})
    preview = preview_file(path, FileLayout())
    assert preview.sheets == ("Products", "Old") and preview.table is None
    assert "several sheets" in preview.problem
    assert preview_file(path, FileLayout(sheet="Old")).table.headers == ("SKU", "Cost")
    assert preview_file(write_csv("A,B\n1,2\n"), FileLayout()).problem is None
