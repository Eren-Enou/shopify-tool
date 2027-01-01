"""Recovering from mistakes: archiving a catalog, wrong-supplier warnings, backup and restore."""

import sqlite3
from dataclasses import replace
from decimal import Decimal

import pytest
from test_profiles import HISTORY, dump, restore

from catalog_intel.cli import main
from catalog_intel.model import CatalogError, CatalogRecord, NormalizedCatalog
from catalog_intel.store import SCHEMA_VERSION, HistorySummary, Store, UnusableHistory
from catalog_intel.workflow import import_warnings, load_comparison


def catalog(*skus, cost="1"):
    records = [CatalogRecord(i, sku, Decimal(cost)) for i, sku in enumerate(skus, start=2)]
    return NormalizedCatalog(("SKU", "Cost"), tuple(records), ())


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "live.db") as store:
        yield store


def add(store, supplier, mapping, name, *skus):
    snapshot = store.add_snapshot(supplier, name, name, mapping, catalog(*skus))
    store.save_profile(supplier, mapping)
    return snapshot


def test_archiving_leaves_out_a_catalog_and_deletes_nothing(store, tmp_path, mapping):
    acme = store.add_supplier("acme", "Acme")
    wrong_mapping = replace(mapping, fields={"sku": "Code", "cost": "Net"})
    add(store, acme, mapping, "jan", "A", "B")
    add(store, acme, mapping, "feb", "A", "C")
    add(store, acme, wrong_mapping, "wrong", "X", "Y")
    history = dump(tmp_path / "live.db")

    store.archive_snapshot(3)
    store.archive_snapshot(3)  # twice is harmless
    assert [s.id for s in store.snapshots(acme)] == [1, 2]
    assert [bool(s.archived_at) for s in store.snapshots(acme, archived=True)] == [0, 0, 1]
    comparison = load_comparison(store, acme)
    assert (comparison.old.id, comparison.new.id) == (1, 2)
    # The next import must not start from the mistaken file's columns.
    assert store.profile(acme) == mapping
    with pytest.raises(CatalogError, match="Snapshot 3 is archived"):
        load_comparison(store, acme, 2, 3)
    with pytest.raises(CatalogError, match="already imported as catalog 3. That catalog is arch"):
        add(store, acme, wrong_mapping, "wrong", "X", "Y")
    assert dump(tmp_path / "live.db") == history

    store.unarchive_snapshot(3)
    assert load_comparison(store, acme).new.id == 3
    assert store.profile(acme) == mapping  # what the merchant uses now is not replaced
    assert dump(tmp_path / "live.db") == history


def test_archiving_the_only_catalog(store, mapping):
    acme = store.add_supplier("acme", "Acme")
    add(store, acme, mapping, "wrong", "X")
    store.archive_snapshot(1)
    assert store.snapshots(acme) == [] and store.profile(acme) is None
    with pytest.raises(CatalogError, match="no imported catalogs"):
        load_comparison(store, acme)
    store.unarchive_snapshot(1)
    assert store.profile(acme) == mapping
    with pytest.raises(CatalogError, match="Snapshot 9 does not exist"):
        store.archive_snapshot(9)


def test_a_file_from_another_supplier_is_pointed_out(store, mapping):
    acme, other = store.add_supplier("acme", "Acme"), store.add_supplier("other", "Other Co")

    def warnings(supplier, sha, *skus, currency="USD"):
        return import_warnings(
            store, supplier, sha, replace(mapping, currency=currency), catalog(*skus)
        )

    assert warnings(acme, "jan", "A", "B") == []  # nothing to judge a first catalog by
    add(store, acme, mapping, "jan", "A", "B", "C", "D")
    add(store, other, mapping, "list", "W", "X", "Y", "Z")
    assert warnings(acme, "feb", "A", "B", "N") == []
    assert warnings(acme, "tiny", "A") == []  # a short update is not suspicious
    assert warnings(acme, "list", "A", "X", "Y", "Z") == [
        "This exact file was already imported for Other Co.",
        "Only 1 of the 4 SKUs in this file are in the last catalog from Acme.",
        "3 of them are in the last catalog from Other Co.",
    ]
    assert "is in USD, but this one is in CAD" in warnings(acme, "f", "A", "B", currency="CAD")[0]
    store.archive_snapshot(2)
    assert len(warnings(acme, "list", "A", "X", "Y", "Z")) == 1


def test_supplier_can_be_renamed(store):
    acme = store.add_supplier("acme", "Acmee")
    assert store.rename_supplier(acme, " Acme ").name == "Acme"
    assert store.supplier("acme").name == "Acme"
    with pytest.raises(CatalogError, match="needs a name"):
        store.rename_supplier(acme, " ")


def test_restore_replaces_history_and_keeps_a_copy(store, tmp_path, mapping):
    acme = store.add_supplier("acme", "Acme")
    add(store, acme, mapping, "jan", "A")
    store.backup(tmp_path / "backup.db")
    before = (tmp_path / "backup.db").read_bytes()
    add(store, acme, mapping, "feb", "A")
    newer = dump(tmp_path / "live.db")

    with Store.open_backup(tmp_path / "backup.db") as backup:
        summary = backup.summary()
        assert summary == HistorySummary(("Acme",), 1, store.snapshot(1).imported_at)
        copies = [store.restore(backup), store.restore(backup)]
    assert [s.source_name for s in store.snapshots(acme)] == ["jan"]
    assert copies[0] != copies[1] and dump(copies[0]) == newer
    assert (tmp_path / "backup.db").read_bytes() == before
    with pytest.raises(sqlite3.IntegrityError, match="cannot be changed"):
        store._db.execute("DELETE FROM record")
    add(store, acme, mapping, "mar", "A")  # still fully usable


@pytest.mark.parametrize("version", [1, 2, 3, 4])
def test_backup_from_an_earlier_version_is_upgraded_in_memory(store, tmp_path, version):
    path = restore(f"schema_v{version}.sql", tmp_path / "old.db")
    before, tables = path.read_bytes(), dump(path)
    with Store.open_backup(path) as backup:
        store.restore(backup)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("old-before*"))
    assert dump(tmp_path / "live.db") == tables
    assert store._db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_unusable_backups_are_refused(store, tmp_path, mapping):
    acme = store.add_supplier("acme", "Acme")
    add(store, acme, mapping, "jan", *(f"SKU-{i}" for i in range(500)))
    good = tmp_path / "good.db"
    store.backup(good)
    live = dump(tmp_path / "live.db")
    bad = tmp_path / "bad.db"

    def refused(message, kind=UnusableHistory):
        with pytest.raises(kind, match=message):
            Store.open_backup(bad)

    refused("Could not read", CatalogError)
    for content in (b"", b"Item,Cost\n"):
        bad.write_bytes(content)
        refused("not a catalog history backup")
    data = good.read_bytes()
    bad.write_bytes(data[: len(data) // 2])
    refused("damaged|not a usable")
    middle = len(data) // 2
    bad.write_bytes(data[:middle] + b"\xff" * 4096 + data[middle + 4096 :])
    refused("damaged|not a usable")

    bad.unlink()
    db = sqlite3.connect(bad)
    db.execute("CREATE TABLE theirs (x)")
    db.commit()
    refused("not a catalog history backup")
    db.close()

    bad.write_bytes(data)
    db = sqlite3.connect(bad)
    db.execute("DROP TRIGGER record_no_delete")
    db.execute("DELETE FROM record WHERE row_number = 5")
    db.commit()
    refused("damaged or incomplete")
    db.executescript(f"PRAGMA user_version = {SCHEMA_VERSION + 1};")
    db.close()
    refused("damaged|newer")
    assert dump(tmp_path / "live.db") == live


def test_version_3_history_and_settings_survive_the_upgrade(tmp_path):
    path = restore("schema_v3.sql", tmp_path / "old.db")
    tables = (*HISTORY, "supplier_profile", "supplier_retail")
    before = dump(path, tables)
    with Store(path) as store:
        northwind = store.supplier("northwind")
        assert store.retail_settings(northwind).target_margin == Decimal("0.375")
        assert len(store.snapshots(northwind)) == 2
    assert dump(path, tables) == before
    assert dump(tmp_path / "old-before-upgrade-from-v3.db", tables) == before


def test_release_candidate_1_history_survives_the_upgrade(tmp_path):
    path = restore("schema_v4.sql", tmp_path / "old.db")
    tables = (*HISTORY, "supplier_profile", "supplier_retail", "snapshot_archive")
    before = dump(path, tables)
    with Store(path) as store:
        northwind = store.supplier("northwind")
        assert store.retail_settings(northwind).mapping.vendor is None
        assert [s.id for s in store.snapshots(northwind)] == [1, 2]
        assert [s.id for s in store.snapshots(northwind, archived=True)] == [1, 2, 3]
    assert dump(path, tables) == before
    assert dump(tmp_path / "old-before-upgrade-from-v4.db", tables) == before


def test_catalogs_imported_in_the_wrong_order_can_be_moved(store, tmp_path, mapping):
    acme, other = store.add_supplier("acme", "Acme"), store.add_supplier("other", "Other")
    for name, cost in (("dec", "12"), ("sep", "10")):  # the newer price list came first
        store.add_snapshot(acme, name, name, mapping, catalog("A", cost=cost))
        add(store, other, mapping, f"other-{name}", "Z")
    assert load_comparison(store, acme).changes[0].change.value == "cost_decrease"
    history = dump(tmp_path / "live.db")

    names = [s.source_name for s in store.snapshots(acme)]
    store.move_snapshot(3, newer=True)  # already the newest: nothing happens
    assert [s.source_name for s in store.snapshots(acme)] == names == ["dec", "sep"]
    store.move_snapshot(3, newer=False)
    assert [s.source_name for s in store.snapshots(acme)] == ["sep", "dec"]
    comparison = load_comparison(store, acme)
    assert comparison.changes[0].cost_difference == 2
    assert [s.id for s in store.snapshots(other)] == [2, 4]

    store.add_snapshot(acme, "jan", "jan", mapping, catalog("A", cost="13"))
    assert [s.source_name for s in store.snapshots(acme)] == ["sep", "dec", "jan"]
    store.move_snapshot(5, newer=False)
    store.move_snapshot(5, newer=False)
    assert [s.source_name for s in store.snapshots(acme)] == ["jan", "sep", "dec"]
    assert dump(tmp_path / "live.db")["snapshot"][:4] == history["snapshot"]


def test_archive_on_the_command_line(tmp_path, capsys, write_csv, mapping):
    db = ["--db", str(tmp_path / "a.db")]
    (tmp_path / "m.json").write_text(mapping.to_json())
    main([*db, "add-supplier", "acme", "Acme"])
    path = write_csv("SKU,Name,Cost\nA,x,1\n")
    main([*db, "import", str(path), "--supplier", "acme", "--mapping", str(tmp_path / "m.json")])
    assert main([*db, "archive", "1"]) == 0
    assert "now archived. Nothing was deleted" in capsys.readouterr().out
    main([*db, "snapshots", "--supplier", "acme"])
    assert "(archived)" in capsys.readouterr().out
    assert main([*db, "unarchive", "1"]) == 0
    main([*db, "snapshots", "--supplier", "acme"])
    assert "(archived)" not in capsys.readouterr().out
