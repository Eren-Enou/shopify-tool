"""Excel report of a comparison, for acting on or sending to someone else."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterable, Sequence
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, localcontext
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.styles.cell_style import StyleArray
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from . import __version__
from .compare import Change, ProductChange
from .describe import (
    CHANGE_LABELS,
    GROUP_LABELS,
    LARGE_COST_INCREASE,
    MARGIN_LABELS,
    UNIT_COST_NOTE,
    attention,
    attention_text,
    cautions,
    information_changes,
    notes,
    price_rise,
)
from .model import UNITS, CatalogError, Issue, Severity, Snapshot
from .pricing import Profitability, currency_unit
from .workflow import Results

HEADER_FILL = PatternFill("solid", fgColor="E8EEF4")
ATTENTION_FILL = PatternFill("solid", fgColor="FBE3E4")
BOLD = Font(name="Calibri", size=11, bold=True)
TITLE = Font(name="Calibri", size=14, bold=True)
TOP = Alignment(vertical="top")
# Indented, so that text does not touch a number in the column before it.
TEXT = Alignment(horizontal="left", vertical="top", indent=1)
WRAP = Alignment(horizontal="left", vertical="top", indent=1, wrap_text=True)
RIGHT = Alignment(horizontal="right", vertical="top")
LINE_HEIGHT = 15  # points
PERCENT = "0.00%"


@dataclass(frozen=True)
class _Column:
    heading: str
    width: int
    value: Callable[[ProductChange, Profitability | None], object]
    kind: str = "text"  # "text", "money" or "percent"
    # What the report must contain for the column to mean anything
    needs_earlier: bool = False
    needs_margins: bool = False


def _cost_change(p: ProductChange, _: object) -> Decimal | None:
    if p.cost_difference is None:
        return None
    return p.cost_difference / p.old_cost


COLUMNS = (
    _Column("SKU", 16, lambda p, m: p.sku),
    _Column("Product", 34, lambda p, m: (p.new_rows or p.old_rows)[0].name),
    _Column("Change", 18, lambda p, m: CHANGE_LABELS[p.change], needs_earlier=True),
    _Column("Needs attention", 48, attention_text),
    _Column("Old cost", 12, lambda p, m: p.old_cost, "money", needs_earlier=True),
    _Column("New cost", 12, lambda p, m: p.new_cost, "money"),
    _Column("Cost difference", 15, lambda p, m: p.cost_difference, "money", needs_earlier=True),
    _Column("Cost change", 13, _cost_change, "percent", needs_earlier=True),
    _Column("Your price", 12, lambda p, m: m.retail_price, "money", needs_margins=True),
    _Column(
        "Old gross profit",
        16,
        lambda p, m: m.previous_profit,
        "money",
        needs_earlier=True,
        needs_margins=True,
    ),
    _Column("Gross profit", 13, lambda p, m: m.current_profit, "money", needs_margins=True),
    _Column(
        "Old gross margin",
        17,
        lambda p, m: m.previous_margin,
        "percent",
        needs_earlier=True,
        needs_margins=True,
    ),
    _Column("Gross margin", 14, lambda p, m: m.current_margin, "percent", needs_margins=True),
    _Column("Margin check", 18, lambda p, m: MARGIN_LABELS[m.status], needs_margins=True),
    _Column(
        "Lowest price for target",
        22,
        lambda p, m: m.minimum_retail_price,
        "money",
        needs_margins=True,
    ),
    _Column("Raise price by", 15, lambda p, m: price_rise(m), "money", needs_margins=True),
    _Column(
        "Details changed", 50, lambda p, m: "\n".join(information_changes(p)), needs_earlier=True
    ),
    _Column("Notes", 72, lambda p, m: "\n".join(notes(p, m))),
)

ATTENTION_HEADINGS = (
    "SKU",
    "Product",
    "Needs attention",
    "Old cost",
    "New cost",
    "Cost change",
    "Your price",
    "Old gross margin",
    "Gross margin",
    "Lowest price for target",
    "Raise price by",
    "Notes",
)


def write_report(
    path: Path,
    results: Results,
    skus: Sequence[str],
    showing: str,
    source_paths: Iterable[Path] = (),
) -> None:
    """Write the products in `skus`, in that order, to a new workbook at `path`.

    `showing` describes how they were chosen. An existing file is replaced, because the save
    dialog has already asked, unless it is one of the files the results came from.
    """
    if path.suffix.lower() != ".xlsx":
        raise CatalogError("The report must be saved as an Excel file ending in .xlsx.")
    if not skus:
        raise CatalogError("There are no products to export. Choose another filter or search.")
    _refuse_source_file(path, results, source_paths)

    book = Workbook()
    _summary(book.active, results, len(skus), showing)
    _attention(book.create_sheet("Needs attention"), results, skus)
    _products(book.create_sheet("Products"), results, skus, COLUMNS)
    _problems(book.create_sheet("Problems"), results)
    _save(book, path)


def _refuse_source_file(path: Path, results: Results, source_paths: Iterable[Path]) -> None:
    try:
        if not path.exists():
            return
        same = any(source.exists() and os.path.samefile(path, source) for source in source_paths)
        hashes = {results.comparison.new.source_sha256}
        if results.comparison.old:
            hashes.add(results.comparison.old.source_sha256)
        if results.report:
            hashes.add(results.report.retail.source_sha256)
        same = same or hashlib.sha256(path.read_bytes()).hexdigest() in hashes
    except OSError as exc:
        raise CatalogError(f"Could not check the existing file '{path}': {exc.strerror}.") from exc
    if same:
        raise CatalogError(
            f"'{path.name}' is one of the files this report was made from, so it was not "
            "replaced. Choose another name."
        )


def _save(book: Workbook, path: Path) -> None:
    partial = path.with_name(path.name + ".partial")
    try:
        book.save(partial)
        partial.replace(path)  # an earlier report survives until the new one is complete
    except OSError as exc:
        partial.unlink(missing_ok=True)
        if isinstance(exc, PermissionError):
            raise CatalogError(
                f"'{path.name}' could not be written. If it is open in Excel, close it and try "
                "again. Otherwise choose another folder."
            ) from exc
        raise CatalogError(f"Could not write '{path}': {exc.strerror}.") from exc


def _summary(sheet: Worksheet, results: Results, shown: int, showing: str) -> None:
    sheet.title = "Summary"
    comparison, report = results.comparison, results.report
    new = comparison.new
    sheet.column_dimensions["A"].width = 30
    sheet.column_dimensions["B"].width = 92
    _fit_width(sheet)

    def line(label: str, value: object = None, number_format: str | None = None) -> Cell:
        sheet.append([None])
        row = sheet.max_row
        _text(sheet.cell(row, 1), label)
        sheet.cell(row, 1).alignment = TOP
        cell = sheet.cell(row, 2)
        if isinstance(value, str):
            _text(cell, value)
            cell.alignment = WRAP
            lines = sum(1 + len(t) // 105 for t in value.split("\n"))
            sheet.row_dimensions[row].height = LINE_HEIGHT * lines
        else:
            cell.value = value
            cell.alignment = TEXT
        if number_format:
            cell.number_format = number_format
        return sheet.cell(row, 1)

    def section(title: str) -> None:
        sheet.append([None])
        line(title).font = BOLD

    _text(sheet["A1"], f"Catalog report: {new.supplier.name}")
    sheet["A1"].font = TITLE
    line("Created", f"{datetime.now():%Y-%m-%d %H:%M}, Supplier Catalog Intelligence {__version__}")
    line("Latest catalog", _describe_snapshot(new, results.catalog_issues))
    line(
        "Compared with",
        _describe_snapshot(comparison.old)
        if comparison.old
        else "Nothing: this is a first catalog",
    )
    line("Currency", new.currency)
    if UNITS in new.mapped_fields:
        line("Cost", UNIT_COST_NOTE)
    line("Products in this report", f"{shown:,} of {len(comparison.changes):,}. Showing: {showing}")
    if report:
        line("Your prices", _describe_retail(results))
        line("Target gross margin", report.target_margin, PERCENT)
    elif results.retail_problem:
        line("Margins", f"Not included. {results.retail_problem}")

    if found := cautions(comparison, report):
        section("Before you rely on this report")
        for caution in found:
            line("Please note", caution)

    # Counts always cover the whole comparison, whatever part of it was exported.
    section("All products that need attention")
    margins = {m.product.sku: m for m in report.products} if report else {}
    reasons = [r for p in comparison.changes for r in attention(p, margins.get(p.sku))[:1]]
    line("Total", len(reasons))
    line(
        "What this means",
        "Sold below cost or below the target margin, sold by you but not in the latest file, cost "
        f"up by {LARGE_COST_INCREASE}% or more, or data that has to be checked. With your prices, "
        "only products in your price file count. The Needs attention sheet lists those among the "
        "exported products, most urgent first.",
    )
    if comparison.old:
        section("All products by catalog change")
        counts = comparison.counts()
        for change, label in CHANGE_LABELS.items():
            if change is not Change.NO_HISTORY:
                line(label, counts[change.value])
    if report:
        section("All products by gross margin")
        groups = report.groups()
        for key, label in GROUP_LABELS.items():
            line(label, len(groups[key]))
        section("How margins are calculated")
        line("Gross profit", "Your price minus wholesale cost.")
        line("Gross margin", "Gross profit divided by your price.")
        line(
            "Not included",
            "Shipping, transaction fees, taxes, overhead and other expenses. This is not net "
            "profit.",
        )
        if comparison.old:
            line(
                "Old figures",
                "Use the earlier wholesale cost with your current price, so the difference shows "
                "only the effect of the cost change.",
            )


def _describe_snapshot(snapshot: Snapshot, issues: Sequence[Issue] = ()) -> str:
    when = datetime.fromisoformat(snapshot.imported_at).astimezone()
    text = f"{snapshot.source_name}, imported {when:%Y-%m-%d}, {snapshot.record_count:,} rows"
    if issues:
        text += f", {len(issues):,} problems (see the Problems sheet)"
    return f"{text}\nFile fingerprint (SHA-256): {snapshot.source_sha256}"


def _describe_retail(results: Results) -> str:
    retail = results.report.retail
    parts = [retail.source_name, f"{len(retail.prices):,} prices"]
    if unmatched := len(results.report.unmatched_retail_skus):
        parts.append(f"{unmatched:,} for products that are in neither catalog")
    if retail.vendor:
        parts.append(f"only the vendor {retail.vendor}")
        parts.append(f"{retail.other_vendor_rows:,} rows of other vendors not used")
    if retail.picture_rows:
        parts.append(f"{retail.picture_rows:,} picture-only rows skipped")
    return f"{', '.join(parts)}\nFile fingerprint (SHA-256): {retail.source_sha256}"


def _attention(sheet: Worksheet, results: Results, skus: Sequence[str]) -> None:
    margins = {m.product.sku: m for m in results.report.products} if results.report else {}
    chosen = set(skus)
    found = {}
    for product in results.comparison.changes:
        margin = margins.get(product.sku)
        if product.sku in chosen and (reasons := attention(product, margin)):
            # The most urgent reason first, and within it the thinnest margin.
            known = margin is not None and margin.current_margin is not None
            found[product.sku] = (reasons[0][0], margin.current_margin if known else 1)
    columns = sorted(
        (c for c in COLUMNS if c.heading in ATTENTION_HEADINGS),
        key=lambda c: ATTENTION_HEADINGS.index(c.heading),
    )
    _products(sheet, results, sorted(found, key=found.get), columns)
    if not found:
        _text(sheet.cell(2, 1), "None of the exported products needs attention.")


def _products(
    sheet: Worksheet, results: Results, skus: Sequence[str], available: Sequence[_Column]
) -> None:
    comparison, report = results.comparison, results.report
    unit = currency_unit(comparison.new.currency)
    columns = [
        c
        for c in available
        if (comparison.old or not c.needs_earlier) and (report or not c.needs_margins)
    ]
    _header(sheet, [(c.heading, c.width) for c in columns])
    for number, column in enumerate(columns, start=1):
        if column.kind != "text":
            sheet.cell(1, number).alignment = RIGHT
    products = {p.sku: p for p in comparison.changes}
    margins = {m.product.sku: m for m in report.products} if report else {}
    styles: dict[tuple, StyleArray] = {}
    for row, sku in enumerate(skus, start=2):
        product, margin = products[sku], margins.get(sku)
        flagged = bool(attention(product, margin)) and available is COLUMNS
        lines = 1
        for number, column in enumerate(columns, start=1):
            value = column.value(product, margin)
            empty = value is None or value == ""  # unknown is left empty, never written as zero
            if empty and not flagged:
                continue
            cell = sheet.cell(row, number)
            number_format, quoted = "General", False
            if not empty and column.kind == "text":
                quoted = _set_text(cell, value)
                number_format = "@"
                if column.width > 40:
                    lines = max(lines, sum(1 + len(t) // column.width for t in value.split("\n")))
            elif not empty:
                number_format = _set_number(cell, value, unit if column.kind == "money" else None)
            # Styling cells one by one is most of the work in a large report, so reuse styles.
            key = (column, number_format, quoted, flagged)
            if key not in styles:
                cell.number_format = number_format
                cell.quotePrefix = quoted
                if column.kind == "text":
                    cell.alignment = WRAP if column.width > 40 else TEXT
                else:
                    cell.alignment = TOP
                if flagged:
                    cell.fill = ATTENTION_FILL
                styles[key] = cell._style
            cell._style = copy(styles[key])
        if lines > 1:  # not every program sizes rows with wrapped text by itself
            sheet.row_dimensions[row].height = LINE_HEIGHT * lines
    _finish(sheet, len(columns), len(skus) + 1)


def _problems(sheet: Worksheet, results: Results) -> None:
    _header(sheet, [("File", 36), ("Row", 8), ("Type", 10), ("Problem", 100)])
    sources: list[tuple[str, Sequence[Issue]]] = [
        (results.comparison.new.source_name, results.catalog_issues)
    ]
    if results.report:
        sources.append((results.report.retail.source_name, results.report.retail.issues))
    row = 1
    for name, issues in sources:
        for issue in issues:
            row += 1
            _text(sheet.cell(row, 1), name)
            sheet.cell(row, 2, issue.row_number)
            _text(sheet.cell(row, 3), "Error" if issue.severity is Severity.ERROR else "Check")
            _text(sheet.cell(row, 4), issue.message)
            sheet.cell(row, 4).alignment = WRAP
    if row == 1:
        row = 2
        _text(sheet.cell(row, 1), "No problems found.")
    _finish(sheet, 4, row)


def _header(sheet: Worksheet, columns: Sequence[tuple[str, int]]) -> None:
    for number, (heading, width) in enumerate(columns, start=1):
        cell = sheet.cell(1, number, heading)
        cell.font = BOLD
        cell.fill = HEADER_FILL
        cell.alignment = TEXT
        sheet.column_dimensions[get_column_letter(number)].width = width


def _finish(sheet: Worksheet, columns: int, rows: int) -> None:
    sheet.freeze_panes = "A2" if sheet.title == "Problems" else "B2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(columns)}{rows}"
    sheet.print_title_rows = "1:1"
    sheet.page_setup.orientation = "landscape"
    _fit_width(sheet)


def _fit_width(sheet: Worksheet) -> None:
    sheet.page_setup.fitToHeight = 0  # as many pages long as needed, one page wide
    sheet.sheet_properties.pageSetUpPr.fitToPage = True


def _text(cell: Cell, value: str) -> None:
    cell.quotePrefix = _set_text(cell, value)
    cell.number_format = "@"


def _set_text(cell: Cell, value: str) -> bool:
    """Store text exactly as text. True if it needs a quote prefix to stay so when edited."""
    cell.value = ILLEGAL_CHARACTERS_RE.sub("\ufffd", value)
    # Supplier text such as "=1+1" must never become a formula in the merchant's Excel.
    cell.data_type = "s"
    return value[:1] in ("=", "+", "-", "@")


def _set_number(cell: Cell, value: Decimal, unit: Decimal | None) -> str:
    """Store a number and return its format. Without a unit it is a fraction shown in percent."""
    if unit is None:
        with localcontext(prec=12):
            cell.value = +value
        return PERCENT
    cell.value = value
    # The currency's usual decimals, or more when the amount has more, so none are hidden.
    usual, exact = -unit.as_tuple().exponent, -value.normalize().as_tuple().exponent
    decimals = max(usual, exact)
    return "#,##0" + ("." + "0" * decimals if decimals else "")
