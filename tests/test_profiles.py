"""Saved supplier mappings, and upgrading databases from before they existed."""

import json
import sqlite3
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from catalog_intel.compare import compare
from catalog_intel.ingest import read_table
from catalog_intel.mapping import RetailMapping
from catalog_intel.model import CatalogError
from catalog_intel.normalize import normalize
from catalog_intel.store import MIGRATIONS, SCHEMA_VERSION, RetailSettings, Store

DATA = Path(__file__).parent / "data"
HISTORY = ("supplier", "snapshot", "record", "issue")


def dump(path, tables=HISTORY):
    db = sqlite3.connect(path)
    try:
        return {t: db.execute(f"SELECT * FROM {t}").fetchall() for t in tables}
    finally:
        db.close()


def restore(dump_name, path):
    db = sqlite3.connect(path)
    db.executescript((DATA / dump_name).read_text(encoding="utf-8"))
    db.close()
    return path


@pytest.fixture
def v1_path(tmp_path):
    return restore("schema_v1.sql", tmp_path / "old.db")


def test_profile_is_saved_per_supplier_and_replaceable(tmp_path, mapping):
    path = tmp_path / "a.db"
    changed = replace(mapping, fields={"sku": "Code", "cost": "Net"}, header_row=3)
    with Store(path) as store:
        acme, other = store.add_supplier("acme", "Acme"), store.add_supplier("other", "Other")
        assert store.profile(acme) is None
        store.save_profile(acme, mapping)
    with Store(path) as store:
        assert store.profile(acme) == mapping
        assert store.profile(other) is None
        store.save_profile(acme, changed)
        assert store.profile(acme) == changed


def test_changing_a_profile_leaves_snapshots_alone(tmp_path, mapping, write_csv):
    path = tmp_path / "a.db"
    table = read_table(write_csv("SKU,Name,Cost\n007,Mug,1\n"), mapping)
    with Store(path) as store:
        acme = store.add_supplier("acme", "Acme")
        store.save_profile(acme, mapping)
        store.add_snapshot(acme, "a.csv", table.sha256, mapping, normalize(table, mapping))
        before = dump(path)
        store.save_profile(acme, replace(mapping, fields={"sku": "Code", "cost": "Net"}))
        assert dump(path) == before
        assert json.loads(before["snapshot"][0][6])["fields"] == mapping.fields
        assert store.snapshot(1).mapped_fields == tuple(sorted(mapping.fields))


def test_version_1_database_is_upgraded_without_losing_history(v1_path, mapping):
    before = dump(v1_path)
    assert len(before["snapshot"]) == 2 and len(before["record"]) == 21
    with Store(v1_path) as store:
        northwind = store.supplier("northwind")
        assert store.profile(northwind) is None
        store.save_profile(northwind, mapping)
        counts = compare(store.snapshot(1), store.snapshot(2)).counts()
        assert counts["cost_increase"] == 2 and counts["missing"] == 2
    assert dump(v1_path) == before
    db = sqlite3.connect(v1_path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        db.execute("DELETE FROM record")
    db.close()
    with Store(v1_path) as store:
        assert store.profile(northwind) == mapping


@pytest.mark.parametrize("version", ["v1", "v2", "v3"])
def test_upgraded_and_new_databases_have_the_same_tables(version, tmp_path):
    def schema(path):
        Store(path).close()
        db = sqlite3.connect(path)
        rows = db.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL")
        found = {(kind, name, " ".join(sql.split())) for kind, name, sql in rows}
        db.close()
        return found

    old = restore(f"schema_{version}.sql", tmp_path / "old.db")
    assert schema(old) == schema(tmp_path / "new.db")


def test_failed_upgrade_changes_nothing(v1_path, monkeypatch):
    before = v1_path.read_bytes()
    broken = (MIGRATIONS[0], MIGRATIONS[1] + "CREATE TABLE supplier (x);")
    monkeypatch.setattr("catalog_intel.store.MIGRATIONS", broken)
    with pytest.raises(CatalogError, match="not a usable"):
        Store(v1_path)
    assert v1_path.read_bytes() == before


def test_newer_database_is_refused(tmp_path):
    path = tmp_path / "future.db"
    Store(path).close()
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    db.close()
    with pytest.raises(CatalogError, match="newer version"):
        Store(path)


def test_version_2_database_keeps_its_profiles_and_history(tmp_path):
    path = restore("schema_v2.sql", tmp_path / "old.db")
    tables = (*HISTORY, "supplier_profile")
    before = dump(path, tables)
    with Store(path) as store:
        northwind = store.supplier("northwind")
        assert store.profile(northwind).fields["sku"] == "Item No."
        assert store.retail_settings(northwind) is None
    assert dump(path, tables) == before


def test_retail_settings_are_remembered(tmp_path):
    mapping = RetailMapping(fields={"sku": "SKU", "retail_price": "Price"}, currency="USD")
    settings = RetailSettings(mapping, "C:/prices.csv", Decimal("0.375"))
    with Store(tmp_path / "a.db") as store:
        acme, other = store.add_supplier("acme", "Acme"), store.add_supplier("other", "Other")
        store.save_retail_settings(acme, settings)
        assert store.retail_settings(acme) == settings
        assert store.retail_settings(other) is None
        store.save_retail_settings(acme, replace(settings, target_margin=Decimal("0.5")))
        assert store.retail_settings(acme).target_margin == Decimal("0.5")


def test_backup_is_a_complete_copy(tmp_path):
    path, copy = restore("schema_v2.sql", tmp_path / "live.db"), tmp_path / "copy.db"
    copy.write_text("an earlier backup")
    with Store(path) as store:
        with pytest.raises(CatalogError, match="history in use"):
            store.backup(path)
        with pytest.raises(CatalogError, match="could not be written"):
            store.backup(tmp_path / "no such folder" / "copy.db")
        store.backup(copy)
    assert dump(copy) == dump(path)
    # Opening an older history first keeps a copy of it as it was.
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "copy.db",
        "live-before-upgrade-from-v2.db",
        "live.db",
    ]
    db = sqlite3.connect(tmp_path / "live-before-upgrade-from-v2.db")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    db.close()
