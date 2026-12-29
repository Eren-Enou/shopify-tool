"""Turn source rows into canonical records, reporting every value that could not be used."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from .ingest import BLANK, Cell, SourceRow, SourceTable
from .mapping import Mapping
from .model import (
    CatalogError,
    CatalogRecord,
    Issue,
    IssueCode,
    NormalizedCatalog,
    RetailPrice,
    Severity,
)

EXCEL_ERRORS = {"#N/A", "#REF!", "#VALUE!", "#NAME?", "#DIV/0!", "#NULL!", "#NUM!"}
SYMBOL_CURRENCIES = {"€": "EUR", "£": "GBP"}
DOLLAR_CURRENCIES = {"USD", "CAD", "AUD", "NZD", "SGD", "HKD", "MXN"}

# Amounts a file must provide, with the codes for an unusable and a zero value.
MONEY_CODES = {
    "cost": (IssueCode.INVALID_COST, IssueCode.ZERO_COST),
    "retail_price": (IssueCode.INVALID_PRICE, IssueCode.ZERO_PRICE),
}


def loose_key(sku: str) -> str:
    """Key for spotting SKUs that are written differently. Never used to match.

    An apostrophe before a number is how some programs keep a spreadsheet from changing it.
    """
    return sku.casefold().lstrip("'").lstrip("0")


def normalize(table: SourceTable, mapping: Mapping) -> NormalizedCatalog:
    columns = mapping.resolve(table.headers)
    issues = list(table.issues)
    records = [_record(row, columns, len(table.headers), mapping, issues) for row in table.rows]

    if not any(r.sku for r in records):
        raise CatalogError("No row has a usable SKU. Check which column is mapped to 'sku'.")
    if not any(r.cost is not None for r in records):
        raise CatalogError(
            "No row has a usable cost. Check which column is mapped to 'cost' "
            f"and that the decimal separator is '{mapping.decimal_separator}'."
        )
    check_repeated_skus(records, issues)
    issues.sort(key=lambda i: i.row_number or 0)
    return NormalizedCatalog(table.headers, tuple(records), tuple(issues), table.blank_rows)


def _record(row, columns, width, mapping, issues) -> CatalogRecord:
    def report(code, severity, message, field=None):
        issues.append(Issue(code, severity, message, row.number, field))

    def cell(field: str) -> Cell:
        index = columns[field]
        return row.cells[index] if index < len(row.cells) else BLANK

    raw = tuple(c.text for c in row.cells)
    sku = read_sku(cell("sku"), report)

    if has_extra_values(row, width, report):
        return CatalogRecord(row.number, sku, None, raw=raw)

    values = {}
    for field in columns:
        source = cell(field)
        if field == "sku":
            continue
        if field in ("cost", "msrp"):
            values[field] = read_money(source, field, mapping, report)
        elif field == "barcode":
            values[field] = _barcode(source, report)
        else:
            values[field] = _text(source, field, report)
    return CatalogRecord(row.number, sku, raw=raw, **values)


def has_extra_values(row: SourceRow, width: int, report) -> bool:
    if not any(c.text.strip() for c in row.cells[width:]):
        return False
    report(
        IssueCode.ROW_SHAPE,
        Severity.ERROR,
        f"The row has more values than the {width} column headers, so its values may be "
        "in the wrong columns. Only the SKU was read.",
    )
    return True


def _identifier_problem(cell: Cell) -> str | None:
    text = cell.text.strip()
    if cell.kind == "formula":
        return "is an Excel formula without a saved result"
    if cell.kind == "date":
        return f"was turned into a date by Excel ({text})"
    if text in EXCEL_ERRORS:
        return f"is an Excel error ({text})"
    if re.fullmatch(r"\d(\.\d+)?[eE]\+\d+", text):
        return f"was shortened to scientific notation ({text})"
    if cell.kind == "number":
        if not text.isdigit():
            return f"is not a whole number or text ({text})"
        if len(text.lstrip("0")) > 15:
            return f"is too long for an Excel number, so digits may have been lost ({text})"
    if not text.isprintable():
        return "contains line breaks or unprintable characters"
    return None


def read_sku(cell: Cell, report) -> str | None:
    text = cell.text.strip()
    if problem := _identifier_problem(cell):
        report(IssueCode.INVALID_SKU, Severity.ERROR, f"The SKU {problem}.", "sku")
        return None
    if not text:
        report(IssueCode.MISSING_SKU, Severity.ERROR, "The SKU is empty.", "sku")
        return None
    if cell.kind == "number" and not text.startswith("0"):
        report(
            IssueCode.NUMERIC_SKU,
            Severity.WARNING,
            f"SKU {text} is stored as a number, so any leading zeros were already lost.",
            "sku",
        )
    return text


def _barcode(cell: Cell, report) -> str | None:
    if problem := _identifier_problem(cell):
        report(
            IssueCode.INVALID_VALUE,
            Severity.WARNING,
            f"The barcode {problem}. It was left blank.",
            "barcode",
        )
        return None
    return cell.text.strip() or None


def _text(cell: Cell, field: str, report) -> str | None:
    text = cell.text.strip()
    if cell.kind == "formula" or text in EXCEL_ERRORS:
        report(
            IssueCode.INVALID_VALUE,
            Severity.WARNING,
            f"The {field} is an Excel formula without a usable result. It was left blank.",
            field,
        )
        return None
    return text or None


def read_money(cell: Cell, field: str, mapping: Mapping, report) -> Decimal | None:
    invalid, zero = MONEY_CODES.get(field, (IssueCode.INVALID_VALUE, None))
    required = field in MONEY_CODES
    severity = Severity.ERROR if required else Severity.WARNING
    label = field.replace("_", " ")
    text = cell.text.strip()
    if cell.kind == "formula":
        report(invalid, severity, f"The {label} is an Excel formula without a saved result.", field)
        return None
    if not text:
        if required:
            report(invalid, severity, f"The {label} is empty.", field)
        return None
    try:
        if cell.kind == "number":
            amount = Decimal(text)
            if amount < 0:
                raise ValueError("is negative")
        else:
            amount = parse_money(text, mapping.currency, mapping.decimal_separator)
    except ValueError as exc:
        report(invalid, severity, f"The {label} '{text}' {exc}.", field)
        return None
    if zero and amount == 0:
        report(zero, Severity.WARNING, f"The {label} is zero.", field)
    return amount


def parse_money(text: str, currency: str, decimal_separator: str) -> Decimal:
    """Parse a price strictly. ValueError messages complete the sentence "The cost 'x' ..."."""
    # "1 234,50": spaces that separate thousands, as many European files write them.
    text = re.sub(
        r"(?<![\d.,])[0-9]{1,3}([ \u00a0\u202f][0-9]{3})+(?!\d)",
        lambda m: re.sub(r"\s", "", m.group()),
        text,
    )
    match = re.fullmatch(r"(-?)\s*([^\d\s.,-]*)\s*(-?[\d.,]+)\s*([^\d\s.,-]*)", text)
    if not match:
        raise ValueError("is not a recognizable amount")
    sign, before, number, after = match.groups()
    for marker in filter(None, (before, after)):
        if marker == "$":
            matches = currency in DOLLAR_CURRENCIES
        else:
            matches = SYMBOL_CURRENCIES.get(marker, marker.upper()) == currency
        if not matches:
            raise ValueError(f"does not match the currency {currency}")
    if sign or number.startswith("-"):
        raise ValueError("is negative")
    group = "," if decimal_separator == "." else "."
    g, d = re.escape(group), re.escape(decimal_separator)
    # ASCII digits only, and thousands separators only where they belong: with '.' as the
    # decimal separator, '12,50' is an error rather than 1250.
    if not re.fullmatch(rf"([0-9]+|[0-9]{{1,3}}({g}[0-9]{{3}})+)?({d}[0-9]+)?", number):
        raise ValueError(f"is not a valid amount when '{decimal_separator}' marks decimals")
    return Decimal(number.replace(group, "").replace(decimal_separator, "."))


def check_repeated_skus(
    records: Sequence[CatalogRecord | RetailPrice], issues: list[Issue]
) -> None:
    rows_by_sku: dict[str, list[int]] = defaultdict(list)
    for record in records:
        if record.sku:
            rows_by_sku[record.sku].append(record.row_number)
    skus_by_loose_key: dict[str, list[str]] = defaultdict(list)
    for sku, rows in rows_by_sku.items():
        skus_by_loose_key[loose_key(sku)].append(sku)
        if len(rows) > 1:
            where = ", ".join(map(str, rows))
            message = f"SKU {sku} appears on rows {where}. No row was chosen over the others."
            issues.extend(
                Issue(IssueCode.DUPLICATE_SKU, Severity.ERROR, message, row, "sku") for row in rows
            )
    for similar in skus_by_loose_key.values():
        if len(similar) > 1:
            message = (
                f"SKUs {', '.join(similar)} differ only by capitals, leading zeros or an "
                "apostrophe. They were kept as separate products."
            )
            row = rows_by_sku[similar[-1]][0]
            issues.append(Issue(IssueCode.SIMILAR_SKU, Severity.WARNING, message, row, "sku"))
