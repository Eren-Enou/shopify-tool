"""Compare two snapshots from one supplier."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from .model import INFO_FIELDS, UNITS, CatalogError, CatalogRecord, Snapshot
from .normalize import loose_key

# When a file lacks this much of the other one, it may be incomplete rather than different.
GAP_PRODUCTS = 5
GAP_SHARE = Decimal("0.25")


class Change(StrEnum):
    NEW = "new"
    MISSING = "missing"  # absent from the latest file; not proof of discontinuation
    COST_INCREASE = "cost_increase"
    COST_DECREASE = "cost_decrease"
    INFO_CHANGED = "info_changed"  # same cost, different product information
    UNCHANGED = "unchanged"
    NO_HISTORY = "no_history"  # first catalog, so there is nothing to compare with
    NEEDS_REVIEW = "needs_review"  # in both files, but duplicated or without a usable cost


def is_gap(absent: int, total: int) -> bool:
    """True when so many of `total` products are absent that the file may be incomplete."""
    return absent >= GAP_PRODUCTS and absent >= total * GAP_SHARE


@dataclass(frozen=True)
class ProductChange:
    sku: str
    change: Change
    old_rows: tuple[CatalogRecord, ...]  # more than one row means a duplicated SKU
    new_rows: tuple[CatalogRecord, ...]
    changed_fields: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    in_doubt: bool = False  # missing from a file that looks incomplete

    @property
    def old_cost(self) -> Decimal | None:
        return self.old_rows[0].cost if len(self.old_rows) == 1 else None

    @property
    def new_cost(self) -> Decimal | None:
        return self.new_rows[0].cost if len(self.new_rows) == 1 else None

    @property
    def cost_difference(self) -> Decimal | None:
        if not self.old_cost or not self.new_cost:  # unknown, or a placeholder of zero
            return None
        return self.new_cost - self.old_cost

    @property
    def cost_change_percent(self) -> Decimal | None:
        if self.cost_difference is None:
            return None
        percent = self.cost_difference / self.old_cost * 100
        return percent.quantize(Decimal("0.01"), ROUND_HALF_UP)


@dataclass(frozen=True)
class IdentifierProblem:
    snapshot_id: int
    kind: str  # "duplicate" or "invalid"
    rows: tuple[int, ...]
    sku: str | None = None


@dataclass(frozen=True)
class Comparison:
    old: Snapshot | None  # None for a supplier's first catalog
    new: Snapshot
    changes: tuple[ProductChange, ...]
    identifier_problems: tuple[IdentifierProblem, ...]
    # Signs that a file was a partial delivery. Its gaps then say nothing about the products.
    latest_incomplete: bool = False
    earlier_incomplete: bool = False

    @property
    def one_has_units(self) -> bool:
        """True when a column with the units per case was used for only one of the files."""
        return self.old is not None and (
            (UNITS in self.old.mapped_fields) != (UNITS in self.new.mapped_fields)
        )

    def of(self, change: Change) -> list[ProductChange]:
        return [c for c in self.changes if c.change is change]

    def counts(self) -> dict[str, int]:
        return {change.value: len(self.of(change)) for change in Change}

    def to_dict(self) -> dict:
        """JSON-ready form. Amounts are strings so that decimals stay exact."""
        return {
            "supplier": {"code": self.new.supplier.code, "name": self.new.supplier.name},
            "currency": self.new.currency,
            "old_snapshot": None if self.old is None else _snapshot_dict(self.old),
            "new_snapshot": _snapshot_dict(self.new),
            "counts": self.counts(),
            "latest_file_may_be_incomplete": self.latest_incomplete,
            "earlier_file_may_be_incomplete": self.earlier_incomplete,
            "changes": [
                {
                    "sku": c.sku,
                    "change": c.change.value,
                    "name": (c.new_rows or c.old_rows)[0].name,
                    "old_cost": amount_text(c.old_cost),
                    "new_cost": amount_text(c.new_cost),
                    "cost_difference": amount_text(c.cost_difference),
                    "cost_change_percent": amount_text(c.cost_change_percent),
                    "changed_fields": {
                        f: {
                            "old": amount_text(getattr(c.old_rows[0], f)),
                            "new": amount_text(getattr(c.new_rows[0], f)),
                        }
                        for f in c.changed_fields
                    },
                    "old_rows": [r.row_number for r in c.old_rows],
                    "new_rows": [r.row_number for r in c.new_rows],
                    "notes": list(c.notes),
                }
                for c in self.changes
            ],
            "identifier_problems": [
                {"snapshot_id": p.snapshot_id, "kind": p.kind, "sku": p.sku, "rows": list(p.rows)}
                for p in self.identifier_problems
            ],
        }


def compare(old: Snapshot, new: Snapshot) -> Comparison:
    if old.supplier.id != new.supplier.id:
        raise CatalogError("Only catalogs from the same supplier can be compared.")
    if old.id == new.id:
        raise CatalogError("Choose two different snapshots to compare.")
    if old.currency != new.currency:
        raise CatalogError(
            f"The catalogs use different currencies ({old.currency} and {new.currency}), "
            "so their costs cannot be compared."
        )

    old_by_sku, new_by_sku = _by_sku(old), _by_sku(new)
    # A column mapped in only one snapshot would make every product look changed.
    shared = [f for f in INFO_FIELDS if f in old.mapped_fields and f in new.mapped_fields]
    changes = [
        _classify(sku, tuple(old_by_sku.get(sku, ())), tuple(new_by_sku.get(sku, ())), shared)
        for sku in sorted(old_by_sku.keys() | new_by_sku.keys())
    ]
    latest_incomplete = is_gap(len(old_by_sku.keys() - new_by_sku.keys()), len(old_by_sku))
    earlier_incomplete = is_gap(len(new_by_sku.keys() - old_by_sku.keys()), len(new_by_sku))
    if latest_incomplete:
        changes = [replace(c, in_doubt=c.change is Change.MISSING) for c in changes]
    return Comparison(
        old,
        new,
        tuple(_note_similar(changes)),
        tuple(_problems(old, old_by_sku) + _problems(new, new_by_sku)),
        latest_incomplete,
        earlier_incomplete,
    )


def first_catalog(new: Snapshot) -> Comparison:
    """A catalog on its own. Its products are not called new, as there is no earlier catalog."""
    by_sku = _by_sku(new)
    changes = []
    for sku in sorted(by_sku):
        product = _classify(sku, (), tuple(by_sku[sku]), ())
        changes.append(replace(product, change=Change.NO_HISTORY))
    return Comparison(None, new, tuple(changes), tuple(_problems(new, by_sku)))


def _by_sku(snapshot: Snapshot) -> dict[str, list[CatalogRecord]]:
    result = defaultdict(list)
    for record in snapshot.records:
        if record.sku is not None:
            result[record.sku].append(record)
    return result


def _classify(sku, old, new, info_fields) -> ProductChange:
    notes = []
    for rows, label in ((old, "earlier"), (new, "latest")):
        if len(rows) > 1:
            notes.append(f"appears {len(rows)} times in the {label} catalog")
        elif rows and rows[0].cost is None:
            notes.append(f"has no usable cost in the {label} catalog")
        elif rows and rows[0].cost == 0:
            # Usually a placeholder. Taken literally, the cost would have dropped by 100%.
            notes.append(f"has a cost of zero in the {label} catalog")
    notes = tuple(notes)

    if not old:
        return ProductChange(sku, Change.NEW, old, new, notes=notes)
    if not new:
        return ProductChange(sku, Change.MISSING, old, new, notes=notes)
    if notes:
        return ProductChange(sku, Change.NEEDS_REVIEW, old, new, notes=notes)

    before, after = old[0], new[0]
    changed = tuple(f for f in info_fields if getattr(before, f) != getattr(after, f))
    if after.cost > before.cost:
        change = Change.COST_INCREASE
    elif after.cost < before.cost:
        change = Change.COST_DECREASE
    elif changed:
        change = Change.INFO_CHANGED
    else:
        change = Change.UNCHANGED
    return ProductChange(sku, change, old, new, changed)


def _note_similar(changes: list[ProductChange]) -> list[ProductChange]:
    """Point out a new SKU that looks like a reformatted missing one, without merging them."""
    by_key = defaultdict(lambda: {Change.NEW: [], Change.MISSING: []})
    for c in changes:
        if c.change in (Change.NEW, Change.MISSING):
            by_key[loose_key(c.sku)][c.change].append(c.sku)
    result = []
    for c in changes:
        if c.change in (Change.NEW, Change.MISSING):
            other = Change.MISSING if c.change is Change.NEW else Change.NEW
            if similar := by_key[loose_key(c.sku)][other]:
                note = f"may be the same product as {other.value} SKU {', '.join(similar)}"
                c = replace(c, notes=(*c.notes, note))
        result.append(c)
    return result


def _problems(snapshot: Snapshot, by_sku) -> list[IdentifierProblem]:
    duplicates = [
        IdentifierProblem(snapshot.id, "duplicate", tuple(r.row_number for r in rows), sku)
        for sku, rows in sorted(by_sku.items())
        if len(rows) > 1
    ]
    invalid = [
        IdentifierProblem(snapshot.id, "invalid", (r.row_number,))
        for r in snapshot.records
        if r.sku is None
    ]
    return duplicates + invalid


def _snapshot_dict(snapshot: Snapshot) -> dict:
    return {
        "id": snapshot.id,
        "source_name": snapshot.source_name,
        "source_sha256": snapshot.source_sha256,
        "imported_at": snapshot.imported_at,
        "record_count": snapshot.record_count,
    }


def amount_text(value: object) -> str | None:
    # format 'f' keeps Decimals out of scientific notation
    return format(value, "f") if isinstance(value, Decimal) else value
