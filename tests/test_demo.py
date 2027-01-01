"""The demonstration tells a story with figures. They have to be the ones on screen."""

from decimal import Decimal as D

import pytest

from catalog_intel import demo
from catalog_intel.describe import attention
from catalog_intel.ingest import read_table
from catalog_intel.normalize import normalize
from catalog_intel.store import Store
from catalog_intel.workflow import import_warnings, load_results


def urgent(results):
    margins = {m.product.sku: m for m in results.report.products}
    found = {p.sku: attention(p, margins[p.sku]) for p in results.comparison.changes}
    return {sku: reasons[0] for sku, reasons in found.items() if reasons}, margins


@pytest.fixture
def store(tmp_path):
    demo.create(tmp_path / "demo.db")
    with Store(tmp_path / "demo.db") as store:
        yield store


def test_the_tips_match_the_results(store):
    results = load_results(store, store.suppliers()[0])
    reasons, margins = urgent(results)
    assert len(reasons) == 12 and "12 products need attention" in demo.TIPS[0]
    newly = [m for m in margins.values() if m.newly_below_target]
    assert len(newly) == 6 and "These 6 products" in demo.TIPS[1]
    assert sum(m.product.cost_change_percent < 6 for m in newly) == 2
    assert results.report.target_margin == D("0.4")
    cedar = margins["CD-101"]
    assert (cedar.product.new_cost, cedar.minimum_retail_price) == (D("9.95"), D("16.59"))
    assert "9.95 / (100% - 40%) = 16.59" in demo.TIPS[2]
    assert demo.NEXT_CATALOG in demo.TIPS[3]


def test_the_next_catalog_needs_no_new_mapping(store):
    supplier = store.suppliers()[0]
    mapping = store.profile(supplier)
    table = read_table(demo.demo_folder() / demo.NEXT_CATALOG, mapping)
    catalog = normalize(table, mapping)
    assert catalog.issues == ()
    assert import_warnings(store, supplier, table.sha256, mapping, catalog) == []
    store.add_snapshot(supplier, demo.NEXT_CATALOG, table.sha256, mapping, catalog)
    results = load_results(store, supplier)
    reasons, margins = urgent(results)
    assert [s for s, m in margins.items() if m.newly_below_target] == ["TX-320"]
    assert reasons["TX-300"][1] == reasons["TX-301"][1] == "Cost up 13%"
    assert results.comparison.old.source_name == demo.CATALOGS[1]
