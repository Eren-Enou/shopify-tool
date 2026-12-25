import sqlite3
from dataclasses import replace
from decimal import Decimal

import pytest

from catalog_intel.model import (
    CatalogError,
    CatalogRecord,
    Issue,
    IssueCode,
    NormalizedCatalog,
    Severity,
)
from catalog_intel.store import Store

CATALOG = NormalizedCatalog(
    headers=("SKU", "Cost"),
    records=(
        CatalogRecord(2, "00123", Decimal("4.50"), name="Café", raw=("00123", "4.50")),
        CatalogRecord(3, None, None, raw=("", "x")),
    ),
    issues=(Issue(IssueCode.MISSING_SKU, Severity.ERROR, "The SKU is empty.", 3, "sku"),),
)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "test.db"


def test_snapshot_survives_reopening(path, mapping):
    with Store(path) as store:
        saved = store.add_snapshot(
            store.add_supplier("ACME", "Acme"), "a.csv", "h", mapping, CATALOG
        )
    with Store(path) as store:
        loaded = store.snapshot(saved.id)
        assert loaded == saved
        assert loaded.records == CATALOG.records
        assert str(loaded.records[0].cost) == "4.50"
        assert store.issues(saved.id) == list(CATALOG.issues)


@pytest.mark.parametrize("table", ["snapshot", "record", "issue"])
def test_history_cannot_be_changed(path, mapping, table):
    with Store(path) as store:
        store.add_snapshot(store.add_supplier("a", "A"), "a.csv", "h", mapping, CATALOG)
    db = sqlite3.connect(path)
    for sql in (f"DELETE FROM {table}", f"UPDATE {table} SET rowid = rowid"):
        if table == "record":
            sql = sql.replace("rowid", "sku")
        with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
            db.execute(sql)
    db.close()


def test_same_file_is_not_imported_twice_by_accident(path, mapping):
    with Store(path) as store:
        acme, other = store.add_supplier("acme", "Acme"), store.add_supplier("other", "Other")
        store.add_snapshot(acme, "a.csv", "h", mapping, CATALOG)
        with pytest.raises(CatalogError, match="already imported as snapshot 1"):
            store.add_snapshot(acme, "renamed.csv", "h", mapping, CATALOG)
        store.add_snapshot(acme, "a.csv", "h", mapping, CATALOG, allow_repeat=True)
        store.add_snapshot(acme, "a.csv", "h", replace(mapping, currency="CAD"), CATALOG)
        store.add_snapshot(other, "a.csv", "h", mapping, CATALOG)
        assert [s.id for s in store.snapshots(acme)] == [1, 2, 3]
        assert [s.id for s in store.snapshots(other)] == [4]


def test_failed_import_leaves_nothing_behind(path, mapping):
    broken = replace(CATALOG, records=(CATALOG.records[0], CATALOG.records[0]))
    with Store(path) as store:
        acme = store.add_supplier("acme", "Acme")
        with pytest.raises(sqlite3.IntegrityError):
            store.add_snapshot(acme, "a.csv", "h", mapping, broken)
        assert store.snapshots(acme) == []


def test_supplier_errors(path):
    with Store(path) as store:
        store.add_supplier("Acme", "Acme")
        assert store.supplier("ACME").code == "acme"
        with pytest.raises(CatalogError, match="already exists"):
            store.add_supplier("acme", "Again")
        with pytest.raises(CatalogError, match="does not exist"):
            store.supplier("acmee")
        with pytest.raises(CatalogError, match="may only use"):
            store.add_supplier("a b", "A")
        with pytest.raises(CatalogError, match="Snapshot 9 does not exist"):
            store.snapshot(9)


def test_foreign_files_are_refused_and_untouched(path):
    path.write_bytes(b"definitely not a database, but long enough" * 40)
    before = path.read_bytes()
    with pytest.raises(CatalogError, match="not a usable"):
        Store(path)
    assert path.read_bytes() == before

    path.unlink()
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE theirs (x)")
    db.close()
    with pytest.raises(CatalogError, match="another application"):
        Store(path)
