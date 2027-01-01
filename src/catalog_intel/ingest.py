"""Read CSV and XLSX files into plain rows of cells. Source files are only ever opened to read."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import NamedTuple

from openpyxl.chartsheet import Chartsheet
from openpyxl.reader.excel import ExcelReader
from openpyxl.utils.exceptions import InvalidFileException

from .mapping import FileLayout, Mapping
from .model import CatalogError, Issue, IssueCode, Severity

DELIMITERS = (",", ";", "\t", "|")
# Python's default of 128 KiB refuses files with long product descriptions.
csv.field_size_limit(16 * 1024 * 1024)


class Cell(NamedTuple):
    text: str
    # "text", "number", "date", or "formula" (an Excel formula with no saved result)
    kind: str = "text"


BLANK = Cell("")


class SourceRow(NamedTuple):
    number: int  # row as the user sees it in a spreadsheet or text editor
    cells: tuple[Cell, ...]


@dataclass(frozen=True)
class SourceFile:
    """Every row of one sheet, before it is known which row holds the column names."""

    name: str
    sha256: str
    rows: tuple[SourceRow, ...]
    issues: tuple[Issue, ...] = ()
    fixed_columns: bool = False  # cells have their own place, as in Excel, and cannot shift


@dataclass(frozen=True)
class SourceTable:
    source_name: str
    sha256: str
    headers: tuple[str, ...]
    rows: tuple[SourceRow, ...]
    blank_rows: int
    issues: tuple[Issue, ...] = ()
    fixed_columns: bool = False


def read_table(path: Path, layout: FileLayout | Mapping) -> SourceTable:
    return table_below(read_file(path, layout), layout.header_row)


def read_file(path: Path, layout: FileLayout | Mapping) -> SourceFile:
    data = _read_bytes(path)

    issues: list[Issue] = []
    suffix = path.suffix.lower()
    if suffix == ".csv":
        rows = _read_csv(data, path.name, layout, issues)
    elif suffix == ".xlsx":
        rows = _read_xlsx(data, path.name, layout)
    else:
        raise CatalogError(
            f"'{path.name}' is not a supported file type. Save it as .xlsx or .csv and try again."
        )
    sha256 = hashlib.sha256(data).hexdigest()
    return SourceFile(path.name, sha256, tuple(rows), tuple(issues), suffix == ".xlsx")


def table_below(file: SourceFile, header_row: int) -> SourceTable:
    header = next((r for r in file.rows if r.number == header_row), None)
    if header is None or not any(c.text.strip() for c in header.cells):
        raise CatalogError(f"No column headers were found on row {header_row}.")
    headers = [c.text.strip() for c in header.cells]
    while not headers[-1]:
        headers.pop()

    body, blank = [], 0
    for row in file.rows:
        if row.number <= header_row:
            continue
        if any(c.text.strip() or c.kind == "formula" for c in row.cells):
            body.append(row)
        else:
            blank += 1
    if not body:
        raise CatalogError(f"'{file.name}' has column headers but no product rows.")
    return SourceTable(
        file.name,
        file.sha256,
        tuple(headers),
        tuple(body),
        blank,
        file.issues,
        file.fixed_columns,
    )


def _read_bytes(path: Path) -> bytes:
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise CatalogError(
            f"'{path}' was not found. It may have been moved or renamed. Choose the file again."
        ) from exc
    except OSError as exc:
        raise CatalogError(
            f"Could not read '{path}': {exc.strerror}. If it is open in another program, close "
            "it and try again."
        ) from exc
    if not data:
        raise CatalogError(f"'{path.name}' is empty.")
    return data


def _decode(data: bytes, name: str, encoding: str | None, issues: list[Issue]) -> str:
    if encoding is None:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            encoding = "utf-16"
        else:
            try:
                return data.decode("utf-8-sig")
            except UnicodeDecodeError:
                encoding = "cp1252"
                issues.append(
                    Issue(
                        IssueCode.ENCODING,
                        Severity.WARNING,
                        "The file is not UTF-8, so it was read as Windows-1252. "
                        "Check that accented characters look right.",
                    )
                )
    try:
        return data.decode(encoding)
    except LookupError as exc:
        raise CatalogError(f"Unknown text encoding '{encoding}'.") from exc
    except UnicodeError as exc:
        raise CatalogError(f"'{name}' could not be read as {encoding} text.") from exc


def _read_csv(data: bytes, name: str, layout: FileLayout, issues: list[Issue]) -> list[SourceRow]:
    text = _decode(data, name, layout.encoding, issues)
    if "\0" in text:
        raise CatalogError(f"'{name}' does not look like a text CSV file.")
    delimiter = layout.delimiter or _detect_delimiter(text, layout.header_row, name)
    # strict: an unclosed quote must fail loudly instead of swallowing the rows after it.
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    rows = []
    start = 1
    try:
        for cells in reader:
            rows.append(SourceRow(start, tuple(Cell(c) for c in cells)))
            start = reader.line_num + 1
    except csv.Error as exc:
        raise CatalogError(
            f"'{name}' has broken quoting in the row starting on line {start}: {exc}. "
            "Nothing was imported."
        ) from exc
    return rows


def _detect_delimiter(text: str, header_row: int, name: str) -> str:
    lines = text.splitlines()
    line = lines[header_row - 1] if len(lines) >= header_row else ""
    # Ignore separators inside quoted headers.
    unquoted = re.sub(r'"[^"]*"', "", line)
    found = [d for d in DELIMITERS if d in unquoted]
    if len(found) > 1:
        raise CatalogError(
            f"The column separator in '{name}' is unclear. Set 'delimiter' in the mapping."
        )
    return found[0] if found else ","


def _read_xlsx(data: bytes, name: str, layout: FileLayout) -> list[SourceRow]:
    with _workbook(data, name) as values:
        sheet = _choose_sheet(values, layout.sheet, name)
        if not _has_formulas(data, values[sheet]):
            return [
                SourceRow(number, tuple(_convert(cell) for cell in row))
                for number, row in enumerate(_iter_rows(values[sheet]), start=1)
            ]
    # Two views of the same file: saved results, and formulas, so that a formula
    # without a saved result is reported instead of looking like an empty cell.
    with _workbook(data, name) as values, _workbook(data, name, formulas=True) as formulas:
        rows = []
        pairs = zip(_iter_rows(values[sheet]), _iter_rows(formulas[sheet]), strict=True)
        for number, (value_row, formula_row) in enumerate(pairs, start=1):
            cells = tuple(_convert(v, f) for v, f in zip(value_row, formula_row, strict=True))
            rows.append(SourceRow(number, cells))
        return rows


def _has_formulas(data: bytes, sheet) -> bool:
    """Most price lists have none. Their sheet then needs to be read only once."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return re.search(rb"<(\w+:)?f[\s/>]", archive.read(sheet._worksheet_path)) is not None


def sheets_with_data(path: Path) -> tuple[str, ...]:
    with _workbook(_read_bytes(path), path.name) as book:
        return tuple(_filled_sheets(book))


class _Reader(ExcelReader):
    def read_chartsheet(self, sheet, rel) -> None:
        # openpyxl fails on some charts. A chart sheet has no rows, so only its place is kept.
        self.wb._sheets.append(Chartsheet(parent=self.wb, title=sheet.name))


@contextmanager
def _workbook(data: bytes, name: str, formulas: bool = False):
    book = None
    try:
        reader = _Reader(io.BytesIO(data), read_only=True, data_only=not formulas)
        reader.read()
        book = reader.wb
        yield book
    except (
        InvalidFileException,
        zipfile.BadZipFile,
        zlib.error,
        LookupError,
        ValueError,
        TypeError,
        AttributeError,
        SyntaxError,  # xml ParseError
        OSError,
        EOFError,
        RuntimeError,  # an encrypted part
    ) as exc:
        raise CatalogError(
            f"'{name}' could not be opened as an Excel workbook. It may be damaged or "
            "password protected. Open it in Excel and save a new .xlsx copy."
        ) from exc
    finally:
        if book is not None:
            book.close()


def _iter_rows(sheet):
    sheet.reset_dimensions()  # some exporters write a wrong size, which would hide rows
    return sheet.iter_rows()


def _filled_sheets(book) -> list[str]:
    return [
        ws.title
        for ws in book.worksheets
        if any(cell.value is not None for row in _iter_rows(ws) for cell in row)
    ]


def _choose_sheet(book, wanted: str | None, name: str) -> str:
    titles = [ws.title for ws in book.worksheets]
    if wanted is not None:
        if wanted not in titles:
            raise CatalogError(
                f"Sheet '{wanted}' was not found in '{name}'. Sheets: {', '.join(titles)}."
            )
        return wanted
    filled = _filled_sheets(book)
    if not filled:
        raise CatalogError(f"'{name}' has no data.")
    if len(filled) > 1:
        raise CatalogError(
            f"'{name}' has several sheets with data: {', '.join(filled)}. "
            "Set 'sheet' in the mapping to choose one."
        )
    return filled[0]


def _convert(cell, formula_cell=None) -> Cell:
    value = cell.value
    if value is None:
        formula = formula_cell is not None and formula_cell.data_type == "f"
        return Cell("", "formula") if formula else BLANK
    if isinstance(value, bool):
        return Cell("TRUE" if value else "FALSE")
    if isinstance(value, int | float):
        # Excel holds 15 significant digits; more would expose binary float noise.
        text = str(value) if isinstance(value, int) else format(value, ".15g")
        zeros = re.fullmatch(r"0+", cell.number_format or "")
        if zeros and text.isdigit():
            # A format such as 00000 is how Excel shows leading zeros on a number.
            text = text.zfill(len(zeros.group()))
        return Cell(text, "number")
    if isinstance(value, datetime | date | time):
        return Cell(value.isoformat(), "date")
    return Cell(str(value))
