"""Command-line front end. Holds presentation only; the work happens in the other modules."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .compare import Change, Comparison, ProductChange
from .describe import cautions
from .ingest import read_table
from .mapping import Mapping, RetailMapping, load_mapping
from .model import CatalogError, Issue, Severity, Supplier
from .normalize import normalize
from .pricing import Profitability, ProfitabilityReport, analyze, parse_target_margin, round_points
from .retail import read_retail_prices
from .store import Store
from .workflow import import_warnings, load_comparison, other_catalogs

HEADINGS = {
    Change.NEW: "New products",
    Change.MISSING: "Missing from the latest catalog (not necessarily discontinued)",
    Change.COST_INCREASE: "Cost increases",
    Change.COST_DECREASE: "Cost decreases",
    Change.INFO_CHANGED: "Product information changed, same cost",
    Change.NEEDS_REVIEW: "Needs review (could not be compared)",
    Change.UNCHANGED: "Unchanged",
}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # older Windows consoles lack some characters
    args = _parser().parse_args(argv)
    try:
        args.run(args)
    except CatalogError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except sqlite3.Error as exc:
        print(f"Error: the catalog database reported a problem: {exc}.", file=sys.stderr)
        return 1
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="catalog-intel", description="Track and compare supplier product catalogs."
    )
    parser.add_argument(
        "--db", default="catalogs.db", help="catalog history file (default: %(default)s)"
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    cmd = commands.add_parser("add-supplier", help="register a supplier")
    cmd.add_argument("code", help="short code, such as acme")
    cmd.add_argument("name", help='full name, such as "Acme Trading"')
    cmd.set_defaults(run=_add_supplier)

    cmd = commands.add_parser("save-mapping", help="save or replace a supplier's column mapping")
    cmd.add_argument("--supplier", required=True)
    cmd.add_argument("--mapping", required=True, type=Path, help="JSON column mapping")
    cmd.set_defaults(run=_save_mapping)

    cmd = commands.add_parser("show-mapping", help="show a supplier's saved column mapping")
    cmd.add_argument("--supplier", required=True)
    cmd.add_argument("--output", type=Path, help="write it to a new JSON file for editing")
    cmd.set_defaults(run=_show_mapping)

    cmd = commands.add_parser("import", help="save a supplier file as a new snapshot")
    cmd.add_argument("file", type=Path)
    cmd.add_argument("--supplier", required=True)
    cmd.add_argument("--mapping", type=Path, help="use this mapping instead of the saved one")
    cmd.add_argument("--check", action="store_true", help="report problems without saving")
    cmd.add_argument("--allow-repeat", action="store_true", help="import an identical file again")
    cmd.set_defaults(run=_import)

    cmd = commands.add_parser("snapshots", help="list a supplier's saved snapshots")
    cmd.add_argument("--supplier", required=True)
    cmd.set_defaults(run=_snapshots)

    for name, change, what in (
        ("archive", Store.archive_snapshot, "leave a mistaken snapshot out of comparisons"),
        ("unarchive", Store.unarchive_snapshot, "bring an archived snapshot back"),
    ):
        cmd = commands.add_parser(name, help=what)
        cmd.add_argument("snapshot", type=int)
        cmd.set_defaults(run=_archive, change=change, done=f"{name}d")

    cmd = commands.add_parser("issues", help="show every problem found in a snapshot")
    cmd.add_argument("snapshot", type=int)
    cmd.set_defaults(run=_issues)

    cmd = commands.add_parser("compare", help="compare two snapshots (default: the last two)")
    cmd.add_argument("--supplier", required=True)
    cmd.add_argument("--old", type=int, help="snapshot number")
    cmd.add_argument("--new", type=int, help="snapshot number")
    cmd.add_argument("--json", type=Path, help="also write the full result to a new JSON file")
    cmd.set_defaults(run=_compare)

    cmd = commands.add_parser(
        "analyze", help="check gross margins, and changes since the last catalog"
    )
    cmd.add_argument("--supplier", required=True)
    cmd.add_argument("--retail", required=True, type=Path, help="CSV or XLSX of your own prices")
    cmd.add_argument("--retail-mapping", required=True, type=Path, help="JSON column mapping")
    cmd.add_argument("--target-margin", required=True, help="percentage, such as 40")
    cmd.add_argument("--old", type=int, help="snapshot number")
    cmd.add_argument("--new", type=int, help="snapshot number")
    cmd.add_argument("--json", type=Path, help="also write the full result to a new JSON file")
    cmd.set_defaults(run=_analyze)
    return parser


def _add_supplier(args) -> None:
    with Store(args.db) as store:
        supplier = store.add_supplier(args.code, args.name)
    print(f"Added supplier {supplier.code} ({supplier.name}).")


def _save_mapping(args) -> None:
    mapping = load_mapping(args.mapping)
    with Store(args.db) as store:
        supplier = store.supplier(args.supplier)
        store.save_profile(supplier, mapping)
    print(f"Saved the column mapping for {supplier.name}. Earlier snapshots are not affected.")


def _show_mapping(args) -> None:
    with Store(args.db) as store:
        mapping = _saved_mapping(store, store.supplier(args.supplier))
    text = json.dumps(json.loads(mapping.to_json()), indent=2, ensure_ascii=False)
    if args.output:
        _write_new_file(args.output, text)
        print(f"Mapping written to {args.output}")
    else:
        print(text)


def _saved_mapping(store: Store, supplier: Supplier) -> Mapping:
    mapping = store.profile(supplier)
    if mapping is None:
        raise CatalogError(f"{supplier.name} has no saved column mapping yet.")
    return mapping


def _import(args) -> None:
    with Store(args.db) as store:
        supplier = store.supplier(args.supplier)
        mapping = load_mapping(args.mapping) if args.mapping else _saved_mapping(store, supplier)
        table = read_table(args.file, mapping)
        catalog = normalize(table, mapping)
        warnings = import_warnings(store, supplier, table.sha256, mapping.currency, catalog)
        if args.check:
            print(f"Checked {table.source_name}: {len(catalog.records)} rows. Nothing was saved.")
        else:
            snapshot = store.add_snapshot(
                supplier,
                table.source_name,
                table.sha256,
                mapping,
                catalog,
                allow_repeat=args.allow_repeat,
            )
            print(
                f"Saved snapshot {snapshot.id} for {supplier.name}: "
                f"{snapshot.record_count} rows from {snapshot.source_name}."
            )
    for warning in warnings:
        print(f"Warning: {warning}")
    if catalog.blank_rows:
        print(f"Skipped {catalog.blank_rows} blank row(s).")
    _print_issues(catalog.issues, limit=20)


def _snapshots(args) -> None:
    with Store(args.db) as store:
        snapshots = store.snapshots(store.supplier(args.supplier), archived=True)
    for s in snapshots:
        archived = "  (archived)" if s.archived_at else ""
        print(f"{s.id:>4}  {s.imported_at}  {s.record_count:>6} rows  {s.source_name}{archived}")
    if not snapshots:
        print("No snapshots yet.")


def _archive(args) -> None:
    with Store(args.db) as store:
        args.change(store, args.snapshot)
        snapshot = store.snapshot(args.snapshot)
    who = snapshot.supplier.name
    print(f"Snapshot {snapshot.id} of {who} is now {args.done}. Nothing was deleted.")


def _issues(args) -> None:
    with Store(args.db) as store:
        store.snapshot(args.snapshot)
        _print_issues(store.issues(args.snapshot))


def _compare_snapshots(args, *, allow_first: bool = False) -> Comparison:
    if (args.old is None) != (args.new is None):
        raise CatalogError("Give both --old and --new, or neither to compare the last two.")
    with Store(args.db) as store:
        supplier = store.supplier(args.supplier)
        comparison = load_comparison(store, supplier, args.old, args.new)
    if comparison.old is None and not allow_first:
        raise CatalogError(f"{supplier.name} needs at least two snapshots to compare.")
    return comparison


def _compare(args) -> None:
    result = _compare_snapshots(args)
    _print_comparison(result)
    _write_result(args.json, result)


def _analyze(args) -> None:
    target = parse_target_margin(args.target_margin)
    mapping = load_mapping(args.retail_mapping, RetailMapping)
    comparison = _compare_snapshots(args, allow_first=True)
    retail = read_retail_prices(args.retail, mapping, comparison.new.supplier)
    with Store(args.db) as store:
        others = other_catalogs(store, comparison.new.supplier, args.retail)
    report = analyze(comparison, retail, target, others)
    _print_comparison(comparison)
    _print_profitability(report)
    _write_result(args.json, report)


def _write_result(path: Path | None, result: Comparison | ProfitabilityReport) -> None:
    if path:
        _write_new_file(path, json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
        print(f"\nFull result written to {path}")


def _write_new_file(path: Path, text: str) -> None:
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(text + "\n")
    except FileExistsError as exc:
        raise CatalogError(f"'{path}' already exists and was not overwritten.") from exc
    except OSError as exc:
        raise CatalogError(f"Could not write '{path}': {exc.strerror}.") from exc


def _print_issues(issues: list[Issue] | tuple[Issue, ...], limit: int | None = None) -> None:
    if not issues:
        print("No problems found.")
        return
    errors = sum(i.severity is Severity.ERROR for i in issues)
    print(f"Problems found: {errors} error(s), {len(issues) - errors} warning(s).")
    # Errors first, so that a cut-off list never hides one behind warnings.
    ordered = sorted(issues, key=lambda i: i.severity is not Severity.ERROR)
    for issue in ordered[:limit]:
        where = f"row {issue.row_number}" if issue.row_number else "file"
        print(f"  {issue.severity.value:<7} {where}: {issue.message}")
    if limit is not None and len(issues) > limit:
        print(f"  ... and {len(issues) - limit} more. Use the 'issues' command to see them all.")


def _print_comparison(result: Comparison) -> None:
    old, new = result.old, result.new
    earlier = f"snapshot {old.id} ({old.source_name}) -> " if old else "first catalog, "
    print(f"{new.supplier.name}: {earlier}", end="")
    print(f"snapshot {new.id} ({new.source_name}), costs in {new.currency}\n")
    if old is None:
        print(f"Products: {len(result.changes)}. There is no earlier catalog to compare with.")
    for caution in cautions(result, None):
        print(f"Warning: {caution}")
    for change, heading in HEADINGS.items() if old else ():
        items = result.of(change)
        print(f"{heading}: {len(items)}")
        if change is not Change.UNCHANGED:
            for item in items:
                print(f"  {_describe(item)}")
    print(f"Duplicate or invalid identifiers: {len(result.identifier_problems)}")
    for problem in result.identifier_problems:
        rows = ", ".join(map(str, problem.rows))
        what = f"SKU {problem.sku} is duplicated" if problem.sku else "no usable SKU"
        print(f"  snapshot {problem.snapshot_id}, row(s) {rows}: {what}")


def _describe(item: ProductChange) -> str:
    name = (item.new_rows or item.old_rows)[0].name
    parts = [f"{item.sku}  {name}" if name else item.sku]
    if item.cost_difference:
        percent = item.cost_change_percent
        suffix = "" if percent is None else f", {percent:+}%"
        parts.append(f"{item.old_cost} -> {item.new_cost} ({item.cost_difference:+}{suffix})")
    elif item.change is Change.NEW and item.new_cost is not None:
        parts.append(f"cost {item.new_cost}")
    elif item.change is Change.MISSING and item.old_cost is not None:
        parts.append(f"last cost {item.old_cost}")
    if item.changed_fields:
        parts.append(f"changed: {', '.join(item.changed_fields)}")
    parts.extend(item.notes)
    return " | ".join(parts)


MARGIN_HEADINGS = {
    "newly_below_target": "Newly below target margin",
    "below_target": "All products below target margin",
    "negative_profit": "Negative gross profit",
    "deteriorated": "Gross profit per unit went down",
    "improved": "Gross profit per unit went up",
    "cannot_evaluate": "Margin could not be evaluated",
    "not_in_latest": "Not in the latest catalog, so no current margin",
}


def _print_profitability(report: ProfitabilityReport) -> None:
    target = f"{(report.target_margin * 100).normalize():f}"
    print(f"\nGross margin against {report.retail.source_name}, target {target}%")
    print("(retail price minus wholesale cost; excludes shipping, fees, taxes and overhead)\n")
    for key, items in report.groups().items():
        print(f"{MARGIN_HEADINGS[key]}: {len(items)}")
        for item in items:
            print(f"  {_describe_margin(item)}")
    if report.shared_skus:
        print(f"SKUs that another supplier uses too: {', '.join(report.shared_skus)}")
    if report.unmatched_retail_skus:
        print(f"Retail SKUs in neither catalog: {', '.join(report.unmatched_retail_skus)}")
    print("\nRetail price file: ", end="")
    _print_issues(report.retail.issues, limit=20)


def _describe_margin(item: Profitability) -> str:
    parts = [item.product.sku]
    if item.current_margin is not None:
        before = "?" if item.previous_margin is None else round_points(item.previous_margin * 100)
        parts.append(f"margin {before}% -> {round_points(item.current_margin * 100)}%")
        parts.append(f"profit {item.current_profit} at {item.retail_price}")
    if item.minimum_retail_price is not None:
        parts.append(f"minimum price for target {item.minimum_retail_price}")
    parts.extend(item.reasons)
    return " | ".join(parts)


if __name__ == "__main__":
    sys.exit(main())
