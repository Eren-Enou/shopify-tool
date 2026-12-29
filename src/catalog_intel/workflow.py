"""Steps shared by the command line and the desktop interface."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .compare import Comparison, compare, first_catalog
from .ingest import SourceTable, read_table, sheets_with_data
from .mapping import FileLayout
from .model import CatalogError, Issue, NormalizedCatalog, Supplier
from .pricing import ProfitabilityReport, analyze
from .retail import read_retail_prices
from .store import Store


@dataclass(frozen=True)
class Preview:
    """A file as read with one layout. `problem` says why there is no table."""

    layout: FileLayout
    sheets: tuple[str, ...] = ()
    table: SourceTable | None = None
    problem: str | None = None


def preview_file(path: Path, layout: FileLayout) -> Preview:
    sheets: tuple[str, ...] = ()
    try:
        if path.suffix.lower() == ".xlsx":
            sheets = sheets_with_data(path)
        return Preview(layout, sheets, read_table(path, layout))
    except CatalogError as exc:
        return Preview(layout, sheets, problem=str(exc))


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
    store: Store, supplier: Supplier, sha256: str, currency: str, catalog: NormalizedCatalog
) -> list[str]:
    """Signs that a file belongs to another supplier. The merchant decides what they mean."""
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
        known = shared(supplier)
        if known * 2 < min(len(skus), len(store.skus(earlier[0].id))):
            warnings.append(
                f"Only {known:,} of the {len(skus):,} SKUs in this file are in the last catalog "
                f"from {supplier.name}."
            )
            others = [(shared(s), s.name) for s in store.suppliers() if s != supplier]
            best, name = max(others, default=(0, ""))
            if best > known:
                warnings.append(f"{best:,} of them are in the last catalog from {name}.")
        if earlier[0].currency != currency:
            warnings.append(
                f"The last catalog from {supplier.name} is in {earlier[0].currency}, but this one "
                f"is in {currency}. Costs in different currencies are not compared."
            )
    return warnings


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
        report = analyze(comparison, retail, settings.target_margin)
    except CatalogError as exc:
        return Results(comparison, issues, retail_problem=str(exc))
    return Results(comparison, issues, report)
