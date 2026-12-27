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

SCHEMA_VERSION = 3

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
)

SNAPSHOT_QUERY = """
SELECT s.id, s.imported_at, s.source_name, s.source_sha256, s.currency, s.mapping_json,
       s.record_count, p.id AS supplier_id, p.code, p.name
FROM snapshot s JOIN supplier p ON p.id = s.supplier_id
"""


@dataclass(frozen=True)
class RetailSettings:
    """Where a supplier's retail prices come from. The prices themselves are not stored."""

    mapping: RetailMapping
    path: str
    target_margin: Decimal


class Store:
    def __init__(self, path: Path | str) -> None:
        try:
            self._db = sqlite3.connect(path)
        except sqlite3.Error as exc:
            raise CatalogError(f"Could not open the catalog database '{path}': {exc}.") from exc
        try:
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA foreign_keys = ON")
            self._prepare(path)
        except sqlite3.Error as exc:
            self._db.close()
            raise CatalogError(f"'{path}' is not a usable catalog database: {exc}.") from exc
        except CatalogError:
            self._db.close()
            raise

    def _prepare(self, path: Path | str) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if not 0 <= version < SCHEMA_VERSION:
            raise CatalogError(f"'{path}' was created by a newer version of this application.")
        if version == 0 and self._db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise CatalogError(f"'{path}' is a database that belongs to another application.")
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
        live = self._db.execute("PRAGMA database_list").fetchone()["file"]
        if path.exists() and live and os.path.samefile(path, live):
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
                "SELECT id FROM snapshot "
                "WHERE supplier_id = ? AND source_sha256 = ? AND mapping_json = ?",
                (supplier.id, source_sha256, mapping.to_json()),
            ).fetchone()
            if repeat and not allow_repeat:
                raise CatalogError(
                    f"This exact file was already imported as snapshot {repeat['id']}."
                )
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

    def snapshots(self, supplier: Supplier) -> list[Snapshot]:
        """A supplier's snapshots, oldest import first, without their records."""
        rows = self._db.execute(
            SNAPSHOT_QUERY + "WHERE s.supplier_id = ? ORDER BY s.id", (supplier.id,)
        )
        return [_snapshot(row) for row in rows]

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
        records=records,
    )


def _record(row: sqlite3.Row) -> CatalogRecord:
    values = {k: row[k] for k in row.keys() if k not in ("snapshot_id", "raw_json")}
    values["cost"] = _to_decimal(values["cost"])
    values["msrp"] = _to_decimal(values["msrp"])
    return CatalogRecord(**values, raw=tuple(json.loads(row["raw_json"])))
