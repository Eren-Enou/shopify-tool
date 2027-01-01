"""Steps shared by the command line and the desktop interface."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .compare import GAP_PRODUCTS, Comparison, compare, first_catalog, is_gap
from .ingest import (
    SourceFile,
    SourceRow,
    SourceTable,
    read_file,
    sheets_with_data,
    table_below,
)
from .mapping import FileLayout, Mapping
from .model import UNITS, CatalogError, Issue, NormalizedCatalog, Supplier
from .normalize import parse_money
from .pricing import OtherCatalog, ProfitabilityReport, analyze
from .retail import read_retail_prices
from .store import Store


@dataclass(frozen=True)
class Preview:
    """A file as read with one layout. `problem` says why there is no table."""

    layout: FileLayout
    sheets: tuple[str, ...] = ()
    table: SourceTable | None = None
    problem: str | None = None
    file: SourceFile | None = None

    @property
    def rows(self) -> tuple[SourceRow, ...]:
        """The top of the file as it is, to find the row with the column names in."""
        return self.file.rows[:PREVIEW_ROWS] if self.file else ()


PREVIEW_ROWS = 40


def preview_file(path: Path, layout: FileLayout, known: Preview | None = None) -> Preview:
    """Read a file to show it. `known` is an earlier preview of it, if the file is unchanged."""
    sheets, file = (known.sheets, known.file) if known else ((), None)
    workbook = path.suffix.lower() == ".xlsx"
    try:
        # In a text file, the separator can depend on the row with the column names.
        if not (workbook and file and known.layout.sheet == layout.sheet):
            file = None
            if workbook:
                sheets = sheets or sheets_with_data(path)
            file = read_file(path, layout)
        return Preview(layout, sheets, table_below(file, layout.header_row), file=file)
    except CatalogError as exc:
        return Preview(layout, sheets, problem=str(exc), file=file)


def supplier_code(name: str, taken: set[str]) -> str:
    """A short code for file names and the command line, made from the supplier's name."""
    words = "".join(c if c.isascii() and c.isalnum() else " " for c in name.lower()).split()
    base = "-".join(words) or "supplier"
    code, number = base, 1
    while code in taken:
        number += 1
        code = f"{base}-{number}"
    return code


def import_warnings(
    store: Store, supplier: Supplier, sha256: str, mapping: Mapping, catalog: NormalizedCatalog
) -> list[str]:
    """Signs that a file is not what it seems to be. The merchant decides what they mean."""
    warnings = [
        f"This exact file was already imported for {s.supplier.name}."
        for s in store.imports_of(sha256)
        if s.supplier != supplier
    ]
    skus = {r.sku for r in catalog.records if r.sku}

    def shared(other: Supplier) -> int:
        latest = store.snapshots(other)[-1:]
        return len(skus & store.skus(latest[0].id)) if latest else 0

    if earlier := store.snapshots(supplier)[-1:]:
        last = store.costs(earlier[0].id)
        known = len(skus & last.keys())
        if known * 2 < min(len(skus), len(last)):
            warnings.append(
                f"Only {known:,} of the {len(skus):,} SKUs in this file are in the last catalog "
                f"from {supplier.name}."
            )
            others = [(shared(s), s.name) for s in store.suppliers() if s != supplier]
            best, name = max(others, default=(0, ""))
            if best > known:
                warnings.append(f"{best:,} of them are in the last catalog from {name}.")
        elif is_gap(len(last) - known, len(last)):
            warnings.append(
                f"{len(last) - known:,} of the {len(last):,} products in the last catalog are not "
                "in this file. If it is only a part of the price list, changes to the other "
                "products cannot be shown. A complete list gives better results."
            )
        if added := _new_amounts(store.headers(earlier[0].id), mapping, catalog):
            warnings.append(
                f"This file has {'a new column' if len(added) == 1 else 'new columns'} with "
                f"numbers: {', '.join(added[:3])}. The cost is still read from "
                f"'{mapping.fields['cost']}'. Check that this is the current price and not an "
                "older one."
            )
        if (UNITS in mapping.fields) != (UNITS in earlier[0].mapped_fields):
            warnings.append(
                "Units per case were used for only one of this file and the last catalog. If the "
                "cost in the other one is for a whole case, cost changes will be wrong."
            )
        if earlier[0].currency != mapping.currency:
            warnings.append(
                f"The last catalog from {supplier.name} is in {earlier[0].currency}, but this one "
                f"is in {mapping.currency}. Costs in different currencies are not compared."
            )
        elif jumped := _doubled_or_halved(last, catalog):
            warnings.append(
                f"The cost of {jumped:,} products at least doubled or halved. Check that the cost "
                "column still holds the wholesale price of one unit, and not of a case or a list "
                "price."
            )
    return warnings


def _new_amounts(
    before: tuple[str, ...], mapping: Mapping, catalog: NormalizedCatalog
) -> list[str]:
    """Columns that were not in the last file and hold amounts for most products.

    Some suppliers put the previous and the current price side by side and name both after their
    dates. The saved mapping then still fits, but reads the price that is now the previous one.
    """
    if mapping.fields["cost"] not in before:
        return []  # the cost column was chosen anew
    found = []
    for index, header in enumerate(catalog.headers):
        if not header or header in before:
            continue
        amounts = sum(_is_amount(r.raw[index : index + 1], mapping) for r in catalog.records)
        if amounts * 2 > len(catalog.records):
            found.append(f"'{header}'")
    return found


def _is_amount(cell: tuple[str, ...], mapping: Mapping) -> bool:
    for separator in {mapping.decimal_separator, "."}:  # a number in Excel always has a point
        try:
            return bool(cell) and parse_money(cell[0].strip(), mapping.currency, separator) > 0
        except ValueError:
            continue
    return False


def _doubled_or_halved(last: dict[str, Decimal | None], catalog: NormalizedCatalog) -> int:
    """How many costs changed that much, if it is most of them. Otherwise 0."""
    pairs = [(last.get(r.sku), r.cost) for r in catalog.records if r.sku]
    pairs = [(old, new) for old, new in pairs if old and new]
    jumped = sum(new >= old * 2 or new * 2 <= old for old, new in pairs)
    return jumped if jumped >= GAP_PRODUCTS and jumped * 2 > len(pairs) else 0


def other_catalogs(store: Store, supplier: Supplier, price_file: Path) -> list[OtherCatalog]:
    """The latest catalog of every other supplier, to notice SKUs that several of them use."""
    found = []
    for other in store.suppliers():
        latest = store.snapshots(other)[-1:] if other != supplier else ()
        if latest:
            settings = store.retail_settings(other)
            # Another supplier limited to its own vendor still draws on the same file.
            same = settings is not None and Path(settings.path) == price_file
            found.append(OtherCatalog(other.name, frozenset(store.skus(latest[0].id)), same))
    return found


def load_comparison(
    store: Store, supplier: Supplier, old_id: int | None = None, new_id: int | None = None
) -> Comparison:
    """Compare two snapshots, by default the last two. A first catalog stands on its own."""
    if new_id is None:
        ids = [s.id for s in store.snapshots(supplier)[-2:]]
        if not ids:
            raise CatalogError(f"{supplier.name} has no imported catalogs yet.")
        new_id = ids[-1]
        old_id = ids[0] if len(ids) == 2 else None
    snapshots = [store.snapshot(i) for i in (old_id, new_id) if i is not None]
    for snapshot in snapshots:
        if snapshot.supplier != supplier:
            raise CatalogError(f"Snapshot {snapshot.id} does not belong to {supplier.name}.")
        if snapshot.archived_at:
            raise CatalogError(f"Snapshot {snapshot.id} is archived. Bring it back to compare it.")
    return compare(*snapshots) if len(snapshots) == 2 else first_catalog(snapshots[0])


@dataclass(frozen=True)
class Results:
    comparison: Comparison
    catalog_issues: tuple[Issue, ...]
    report: ProfitabilityReport | None = None
    retail_problem: str | None = None  # why saved retail prices could not be used


def load_results(
    store: Store, supplier: Supplier, old_id: int | None = None, new_id: int | None = None
) -> Results:
    """The comparison, with margins if this supplier has usable retail price settings."""
    comparison = load_comparison(store, supplier, old_id, new_id)
    issues = tuple(store.issues(comparison.new.id))
    settings = store.retail_settings(supplier)
    if settings is None:
        return Results(comparison, issues)
    try:
        # Read again every time, so that margins follow the merchant's current file.
        retail = read_retail_prices(Path(settings.path), settings.mapping, supplier)
        others = other_catalogs(store, supplier, Path(settings.path))
        report = analyze(comparison, retail, settings.target_margin, others)
    except CatalogError as exc:
        return Results(comparison, issues, retail_problem=str(exc))
    return Results(comparison, issues, report)
