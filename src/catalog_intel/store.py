"""SQLite storage for suppliers and immutable catalog snapshots."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from .mapping import Mapping, RetailMapping
from .model import (
    CatalogError,
    CatalogRecord,
    Issue,
    IssueCode,
    NormalizedCatalog,
    Severity,
    Snapshot,
    Supplier,
)

SCHEMA_VERSION = 5

# Prices are stored as text so that decimals stay exact.
SCHEMA_V1 = """
CREATE TABLE supplier (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);
CREATE TABLE snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES supplier(id),
    imported_at TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    currency TEXT NOT NULL,
    mapping_json TEXT NOT NULL,
    headers_json TEXT NOT NULL,
    record_count INTEGER NOT NULL
);
CREATE INDEX snapshot_supplier ON snapshot(supplier_id);
CREATE TABLE record (
    snapshot_id INTEGER NOT NULL REFERENCES snapshot(id),
    row_number INTEGER NOT NULL,
    sku TEXT,
    cost TEXT,
    name TEXT,
    barcode TEXT,
    brand TEXT,
    category TEXT,
    description TEXT,
    msrp TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, row_number)
) WITHOUT ROWID;
CREATE TABLE issue (
    id INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshot(id),
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    row_number INTEGER,
    field TEXT
);
CREATE INDEX issue_snapshot ON issue(snapshot_id);
""" + "".join(
    f"CREATE TRIGGER {table}_no_{action} BEFORE {action} ON {table} "
    "BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;\n"
    for table in ("snapshot", "record", "issue")
    for action in ("update", "delete")
)

# MIGRATIONS[n] upgrades a version n database to n + 1. A new database runs through all of them,
# so there is only one definition of each version. Never edit a step that has been released.
MIGRATIONS = (
    SCHEMA_V1,
    """
CREATE TABLE supplier_profile (
    supplier_id INTEGER PRIMARY KEY REFERENCES supplier(id),
    mapping_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
""",
    """
CREATE TABLE supplier_retail (
    supplier_id INTEGER PRIMARY KEY REFERENCES supplier(id),
    mapping_json TEXT NOT NULL,
    source_path TEXT NOT NULL,
    target_margin TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
""",
    # Its own table, because snapshots themselves can never be changed.
    """
CREATE TABLE snapshot_archive (
    snapshot_id INTEGER PRIMARY KEY REFERENCES snapshot(id),
    archived_at TEXT NOT NULL
);
""",
    # Only for snapshots that were not imported in the order the supplier sent them.
    """
CREATE TABLE snapshot_order (
    snapshot_id INTEGER PRIMARY KEY REFERENCES snapshot(id),
    place INTEGER NOT NULL
);
""",
)

SNAPSHOT_QUERY = """
SELECT s.id, s.imported_at, s.source_name, s.source_sha256, s.currency, s.mapping_json,
       s.record_count, p.id AS supplier_id, p.code, p.name, a.archived_at,
       coalesce(o.place, s.id) AS place
FROM snapshot s JOIN supplier p ON p.id = s.supplier_id
LEFT JOIN snapshot_archive a ON a.snapshot_id = s.id
LEFT JOIN snapshot_order o ON o.snapshot_id = s.id
"""


@dataclass(frozen=True)
class RetailSettings:
    """Where a supplier's retail prices come from. The prices themselves are not stored."""

    mapping: RetailMapping
    path: str
    target_margin: Decimal


@dataclass(frozen=True)
class HistorySummary:
    suppliers: tuple[str, ...]
    catalogs: int
    last_import: str | None


class UnusableHistory(CatalogError):
    """The history file is damaged or is not one. Restoring a backup can help."""


class Store:
    def __init__(self, path: Path | str, *, _backup: bytes | None = None) -> None:
        try:
            self._db = sqlite3.connect(":memory:" if _backup is not None else path)
        except sqlite3.Error as exc:
            raise CatalogError(f"Could not open the catalog database '{path}': {exc}.") from exc
        try:
            if _backup is not None:
                self._db.deserialize(_backup)
                self._check(path)
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA foreign_keys = ON")
            self._prepare(path)
        except sqlite3.Error as exc:
            self._db.close()
            if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc):
                raise CatalogError(
                    "The catalog history is in use by another window. Close it and try again."
                ) from exc
            raise UnusableHistory(f"'{path}' is not a usable catalog database: {exc}.") from exc
        except CatalogError:
            self._db.close()
            raise

    @classmethod
    def open_backup(cls, path: Path) -> Store:
        """A checked copy of a backup, in memory and in the current format.

        The backup file itself is only read, even when it comes from an earlier version.
        """
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise CatalogError(f"Could not read '{path}': {exc.strerror}.") from exc
        if not data.startswith(b"SQLite format 3\0"):
            raise UnusableHistory(f"'{path.name}' is not a catalog history backup.")
        return cls(path, _backup=data)

    def _check(self, path: Path | str) -> None:
        # An empty database would pass as a new one and replace the history with nothing.
        found = {r[0] for r in self._db.execute("SELECT name FROM sqlite_master")}
        if not {"supplier", "snapshot", "record", "issue"} <= found:
            raise UnusableHistory(f"'{Path(path).name}' is not a catalog history backup.")
        result = self._db.execute("PRAGMA integrity_check(1)").fetchone()[0]
        counts = self._db.execute(
            "SELECT 1 FROM snapshot s WHERE record_count != "
            "(SELECT count(*) FROM record WHERE snapshot_id = s.id)"
        )
        orphans = self._db.execute("PRAGMA foreign_key_check")
        if result != "ok" or counts.fetchone() or orphans.fetchone():
            raise UnusableHistory(
                f"'{Path(path).name}' is damaged or incomplete, so it was not used. "
                "Try an earlier backup."
            )

    def _prepare(self, path: Path | str) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if not 0 <= version < SCHEMA_VERSION:
            raise CatalogError(
                f"'{path}' was created by a newer version of this application. "
                "Install the latest version to open it."
            )
        if version == 0 and self._db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise CatalogError(f"'{path}' is a database that belongs to another application.")
        live = self._file()
        if version and live:
            copy = live.with_name(f"{live.stem}-before-upgrade-from-v{version}.db")
            if not copy.exists():
                self.backup(copy)
        steps = "".join(MIGRATIONS[version:])
        # One transaction: a failed upgrade leaves the database as it was.
        self._db.executescript(
            f"BEGIN IMMEDIATE;{steps}PRAGMA user_version = {SCHEMA_VERSION};COMMIT;"
        )

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def add_supplier(self, code: str, name: str) -> Supplier:
        code, name = code.strip().lower(), name.strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", code):
            raise CatalogError(
                "A supplier code may only use letters, digits, hyphens and underscores."
            )
        if not name:
            raise CatalogError("A supplier needs a name.")
        try:
            with self._db:
                cursor = self._db.execute(
                    "INSERT INTO supplier (code, name) VALUES (?, ?)", (code, name)
                )
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Supplier '{code}' already exists.") from exc
        return Supplier(cursor.lastrowid, code, name)

    def rename_supplier(self, supplier: Supplier, name: str) -> Supplier:
        if not (name := name.strip()):
            raise CatalogError("A supplier needs a name.")
        with self._db:
            self._db.execute("UPDATE supplier SET name = ? WHERE id = ?", (name, supplier.id))
        return Supplier(supplier.id, supplier.code, name)

    def suppliers(self) -> list[Supplier]:
        rows = self._db.execute("SELECT id, code, name FROM supplier ORDER BY code")
        return [Supplier(*row) for row in rows]

    def supplier(self, code: str) -> Supplier:
        wanted = code.strip().lower()
        for supplier in self.suppliers():
            if supplier.code == wanted:
                return supplier
        raise CatalogError(f"Supplier '{code}' does not exist. Add it first.")

    def save_profile(self, supplier: Supplier, mapping: Mapping) -> None:
        """Set the mapping to use for future imports. Snapshots keep their own copy of theirs."""
        with self._db:
            self._db.execute(
                "INSERT INTO supplier_profile (supplier_id, mapping_json, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT (supplier_id) DO UPDATE "
                "SET mapping_json = excluded.mapping_json, updated_at = excluded.updated_at",
                (supplier.id, mapping.to_json(), _now()),
            )

    def profile(self, supplier: Supplier) -> Mapping | None:
        row = self._db.execute(
            "SELECT mapping_json FROM supplier_profile WHERE supplier_id = ?", (supplier.id,)
        ).fetchone()
        return None if row is None else Mapping.from_dict(json.loads(row["mapping_json"]))

    def save_retail_settings(self, supplier: Supplier, settings: RetailSettings) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO supplier_retail VALUES (?, ?, ?, ?, ?)",
                (
                    supplier.id,
                    settings.mapping.to_json(),
                    settings.path,
                    str(settings.target_margin),
                    _now(),
                ),
            )

    def retail_settings(self, supplier: Supplier) -> RetailSettings | None:
        row = self._db.execute(
            "SELECT * FROM supplier_retail WHERE supplier_id = ?", (supplier.id,)
        ).fetchone()
        if row is None:
            return None
        mapping = RetailMapping.from_dict(json.loads(row["mapping_json"]))
        return RetailSettings(mapping, row["source_path"], Decimal(row["target_margin"]))

    def backup(self, path: Path) -> None:
        """Write a complete copy of the history to `path`, replacing a file already there."""
        live = self._file()
        if live and path.exists() and os.path.samefile(path, live):
            raise CatalogError("Choose a different file: this is the catalog history in use.")
        partial = path.with_name(path.name + ".partial")
        try:
            copy = sqlite3.connect(partial)
            try:
                self._db.backup(copy)
            finally:
                copy.close()
            partial.replace(path)  # an earlier backup survives until the new one is complete
        except (OSError, sqlite3.Error) as exc:
            partial.unlink(missing_ok=True)
            raise CatalogError(f"The backup could not be written to '{path}': {exc}.") from exc

    def _file(self) -> Path | None:
        name = self._db.execute("PRAGMA database_list").fetchone()["file"]
        return Path(name) if name else None

    def summary(self) -> HistorySummary:
        count, last = self._db.execute("SELECT count(*), max(imported_at) FROM snapshot").fetchone()
        names = sorted((s.name for s in self.suppliers()), key=str.casefold)
        return HistorySummary(tuple(names), count, last)

    def restore(self, backup: Store) -> Path:
        """Replace this history with an opened backup. Returns a copy of what was replaced."""
        live = self._file()
        stamp = f"{datetime.now():%Y-%m-%d-%H%M%S}"
        copy = live.with_name(f"{live.stem}-before-restore-{stamp}.db")
        number = 1
        while copy.exists():
            number += 1
            copy = live.with_name(f"{live.stem}-before-restore-{stamp}-{number}.db")
        self.backup(copy)
        try:
            backup._db.backup(self._db)  # one transaction: a failure keeps the current history
        except sqlite3.Error as exc:
            raise CatalogError(
                f"The backup could not be restored: {exc}. Your current history was kept."
            ) from exc
        return copy

    def add_snapshot(
        self,
        supplier: Supplier,
        source_name: str,
        source_sha256: str,
        mapping: Mapping,
        catalog: NormalizedCatalog,
        *,
        allow_repeat: bool = False,
    ) -> Snapshot:
        """Save a new snapshot in one transaction. Existing snapshots are never touched."""
        with self._db:
            repeat = self._db.execute(
                "SELECT s.id, a.archived_at FROM snapshot s "
                "LEFT JOIN snapshot_archive a ON a.snapshot_id = s.id "
                "WHERE supplier_id = ? AND source_sha256 = ? AND mapping_json = ? "
                "ORDER BY a.archived_at IS NOT NULL",
                (supplier.id, source_sha256, mapping.to_json()),
            ).fetchone()
            if repeat and not allow_repeat:
                message = f"This exact file was already imported as catalog {repeat['id']}."
                if repeat["archived_at"]:
                    message += " That catalog is archived. Bring it back in the catalog history."
                raise CatalogError(message)
            snapshot_id = self._db.execute(
                "INSERT INTO snapshot (supplier_id, imported_at, source_name, source_sha256, "
                "currency, mapping_json, headers_json, record_count) VALUES (?,?,?,?,?,?,?,?)",
                (
                    supplier.id,
                    _now(),
                    source_name,
                    source_sha256,
                    mapping.currency,
                    mapping.to_json(),
                    json.dumps(catalog.headers, ensure_ascii=False),
                    len(catalog.records),
                ),
            ).lastrowid
            self._db.executemany(
                "INSERT INTO record VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    (
                        snapshot_id,
                        r.row_number,
                        r.sku,
                        _to_text(r.cost),
                        r.name,
                        r.barcode,
                        r.brand,
                        r.category,
                        r.description,
                        _to_text(r.msrp),
                        json.dumps(r.raw, ensure_ascii=False),
                    )
                    for r in catalog.records
                ),
            )
            self._db.executemany(
                "INSERT INTO issue (code, severity, message, row_number, field, snapshot_id) "
                "VALUES (?,?,?,?,?,?)",
                ((*astuple(issue), snapshot_id) for issue in catalog.issues),
            )
        return self.snapshot(snapshot_id)

    def snapshots(self, supplier: Supplier, *, archived: bool = False) -> list[Snapshot]:
        """A supplier's snapshots, oldest first, without their records.

        That is the order of import, unless the merchant changed it with `move_snapshot`.

        Archived ones are left out unless `archived` is true.
        """
        rows = self._db.execute(
            SNAPSHOT_QUERY + "WHERE s.supplier_id = ? ORDER BY place", (supplier.id,)
        )
        return [_snapshot(row) for row in rows if archived or not row["archived_at"]]

    def archive_snapshot(self, snapshot_id: int) -> None:
        """Leave a snapshot out of comparisons. Nothing is deleted and it can be brought back."""
        snapshot = self.snapshot(snapshot_id)
        if snapshot.archived_at:
            return
        supplier = snapshot.supplier
        with self._db:
            self._db.execute("INSERT INTO snapshot_archive VALUES (?, ?)", (snapshot_id, _now()))
            # The columns learned from a mistaken file must not be offered for the next one.
            self._db.execute(
                "DELETE FROM supplier_profile WHERE supplier_id = ? AND mapping_json = ?",
                (supplier.id, self._mapping_json(snapshot_id)),
            )
            self._remember_latest_mapping(supplier)

    def unarchive_snapshot(self, snapshot_id: int) -> None:
        supplier = self.snapshot(snapshot_id).supplier
        with self._db:
            self._db.execute("DELETE FROM snapshot_archive WHERE snapshot_id = ?", (snapshot_id,))
            self._remember_latest_mapping(supplier)

    def move_snapshot(self, snapshot_id: int, *, newer: bool) -> None:
        """Swap a snapshot's place with the next newer or older one of its supplier."""
        supplier = self.snapshot(snapshot_id).supplier
        rows = self._db.execute(
            SNAPSHOT_QUERY + "WHERE s.supplier_id = ? ORDER BY place", (supplier.id,)
        ).fetchall()
        index = next(i for i, row in enumerate(rows) if row["id"] == snapshot_id)
        other = index + (1 if newer else -1)
        if not 0 <= other < len(rows):
            return
        # Places are the ids of the supplier's own snapshots, so a new import is always the newest.
        swapped = ((rows[index], rows[other]), (rows[other], rows[index]))
        with self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO snapshot_order VALUES (?, ?)",
                [(row["id"], place["place"]) for row, place in swapped],
            )

    def _mapping_json(self, snapshot_id: int) -> str:
        return self._db.execute(
            "SELECT mapping_json FROM snapshot WHERE id = ?", (snapshot_id,)
        ).fetchone()[0]

    def _remember_latest_mapping(self, supplier: Supplier) -> None:
        """Give a supplier without a profile the mapping of its latest catalog, if it has one."""
        if active := self.snapshots(supplier):
            self._db.execute(
                "INSERT OR IGNORE INTO supplier_profile VALUES (?, ?, ?)",
                (supplier.id, self._mapping_json(active[-1].id), _now()),
            )

    def imports_of(self, source_sha256: str) -> list[Snapshot]:
        """Active snapshots of any supplier made from exactly this file."""
        rows = self._db.execute(
            SNAPSHOT_QUERY + "WHERE s.source_sha256 = ? AND a.snapshot_id IS NULL ORDER BY s.id",
            (source_sha256,),
        )
        return [_snapshot(row) for row in rows]

    def skus(self, snapshot_id: int) -> set[str]:
        rows = self._db.execute(
            "SELECT sku FROM record WHERE snapshot_id = ? AND sku IS NOT NULL", (snapshot_id,)
        )
        return {row[0] for row in rows}

    def costs(self, snapshot_id: int) -> dict[str, Decimal | None]:
        """Cost by SKU. For a SKU on several rows it is None, as no row is chosen over another."""
        rows = self._db.execute(
            "SELECT sku, CASE count(*) WHEN 1 THEN max(cost) END FROM record "
            "WHERE snapshot_id = ? AND sku IS NOT NULL GROUP BY sku",
            (snapshot_id,),
        )
        return {sku: _to_decimal(cost) for sku, cost in rows}

    def headers(self, snapshot_id: int) -> tuple[str, ...]:
        row = self._db.execute(
            "SELECT headers_json FROM snapshot WHERE id = ?", (snapshot_id,)
        ).fetchone()
        return tuple(json.loads(row[0]))

    def snapshot(self, snapshot_id: int) -> Snapshot:
        """One snapshot with all of its records."""
        row = self._db.execute(SNAPSHOT_QUERY + "WHERE s.id = ?", (snapshot_id,)).fetchone()
        if row is None:
            raise CatalogError(f"Snapshot {snapshot_id} does not exist.")
        records = self._db.execute(
            "SELECT * FROM record WHERE snapshot_id = ? ORDER BY row_number", (snapshot_id,)
        )
        return _snapshot(row, tuple(_record(r) for r in records))

    def issues(self, snapshot_id: int) -> list[Issue]:
        rows = self._db.execute(
            "SELECT code, severity, message, row_number, field FROM issue "
            "WHERE snapshot_id = ? ORDER BY id",
            (snapshot_id,),
        )
        return [Issue(IssueCode(r[0]), Severity(r[1]), *r[2:]) for r in rows]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _to_text(amount: Decimal | None) -> str | None:
    return None if amount is None else str(amount)


def _to_decimal(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _snapshot(row: sqlite3.Row, records: tuple[CatalogRecord, ...] = ()) -> Snapshot:
    return Snapshot(
        id=row["id"],
        supplier=Supplier(row["supplier_id"], row["code"], row["name"]),
        imported_at=row["imported_at"],
        source_name=row["source_name"],
        source_sha256=row["source_sha256"],
        currency=row["currency"],
        mapped_fields=tuple(json.loads(row["mapping_json"])["fields"]),
        record_count=row["record_count"],
        archived_at=row["archived_at"],
        records=records,
    )


def _record(row: sqlite3.Row) -> CatalogRecord:
    values = {k: row[k] for k in row.keys() if k not in ("snapshot_id", "raw_json")}
    values["cost"] = _to_decimal(values["cost"])
    values["msrp"] = _to_decimal(values["msrp"])
    return CatalogRecord(**values, raw=tuple(json.loads(row["raw_json"])))
