"""Explicit mapping from supplier columns to canonical fields.

Nothing here guesses: every mapped column is named by the user, and anything ambiguous is an error.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import ClassVar

from .model import CANONICAL_FIELDS, REQUIRED_FIELDS, UNITS, CatalogError


@dataclass(frozen=True)
class FileLayout:
    """How to read a file, before its columns have been mapped."""

    header_row: int = 1
    sheet: str | None = None
    delimiter: str | None = None
    encoding: str | None = None


@dataclass(frozen=True)
class Mapping:
    REQUIRED: ClassVar[tuple[str, ...]] = REQUIRED_FIELDS
    AVAILABLE: ClassVar[tuple[str, ...]] = (*CANONICAL_FIELDS, UNITS)

    fields: dict[str, str]  # canonical field -> supplier column header
    currency: str
    decimal_separator: str = "."
    header_row: int = 1
    sheet: str | None = None
    delimiter: str | None = None
    encoding: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.fields, dict) or not all(
            isinstance(v, str) and v.strip() for v in self.fields.values()
        ):
            raise CatalogError("Mapping 'fields' must pair each field with a column name.")
        unknown = sorted(set(self.fields) - set(self.AVAILABLE))
        if unknown:
            raise CatalogError(
                f"Unknown field(s) in mapping: {', '.join(unknown)}. "
                f"Available fields: {', '.join(self.AVAILABLE)}."
            )
        missing = [f for f in self.REQUIRED if f not in self.fields]
        if missing:
            raise CatalogError(f"The mapping must include: {', '.join(missing)}.")
        columns = Counter(v.strip() for v in self.fields.values())
        reused = [c for c, n in columns.items() if n > 1]
        if reused:
            raise CatalogError(f"Column '{reused[0]}' is mapped to more than one field.")
        if not isinstance(self.currency, str) or not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise CatalogError("Mapping 'currency' must be a three-letter code such as USD.")
        if self.decimal_separator not in (".", ","):
            raise CatalogError("Mapping 'decimal_separator' must be '.' or ','.")
        if type(self.header_row) is not int or self.header_row < 1:
            raise CatalogError("Mapping 'header_row' must be a whole number, 1 or greater.")
        for option in ("sheet", "delimiter", "encoding"):
            value = getattr(self, option)
            if value is not None and not (isinstance(value, str) and value):
                raise CatalogError(f"Mapping '{option}' must be text.")
        if self.delimiter is not None and (len(self.delimiter) != 1 or self.delimiter in '"\r\n'):
            raise CatalogError("Mapping 'delimiter' must be a single character.")

    @property
    def layout(self) -> FileLayout:
        return FileLayout(self.header_row, self.sheet, self.delimiter, self.encoding)

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: object) -> Mapping:
        if not isinstance(data, dict):
            raise CatalogError("A mapping file must contain a JSON object.")
        allowed = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - allowed)
        if unknown:
            raise CatalogError(f"Unknown mapping option(s): {', '.join(unknown)}.")
        for required in ("fields", "currency"):
            if required not in data:
                raise CatalogError(f"The mapping file is missing '{required}'.")
        return cls(**data)

    def resolve(self, headers: tuple[str, ...]) -> dict[str, int]:
        """Return canonical field -> column index, or explain why the file does not fit."""
        problems = []
        resolved = {}
        for name, column in self.fields.items():
            column = column.strip()
            matches = [i for i, h in enumerate(headers) if h == column]
            if len(matches) == 1:
                resolved[name] = matches[0]
            elif matches:
                problems.append(
                    f"'{column}' (for {name}) appears {len(matches)} times in the header row, "
                    "so it is unclear which column to use"
                )
            else:
                near = [h for h in headers if h.casefold() == column.casefold()]
                hint = f" (did you mean '{near[0]}'?)" if near else ""
                problems.append(f"'{column}' (for {name}) was not found{hint}")
        if problems:
            found = ", ".join(h or "(blank)" for h in headers)
            raise CatalogError(
                f"The mapping does not fit this file: {'; '.join(problems)}. "
                f"Columns found: {found}."
            )
        return resolved


@dataclass(frozen=True)
class RetailMapping(Mapping):
    """Mapping for a merchant's own price file, which has the same layout options."""

    REQUIRED: ClassVar[tuple[str, ...]] = ("sku", "retail_price")
    AVAILABLE: ClassVar[tuple[str, ...]] = REQUIRED

    vendor: str | None = None  # use only this vendor's rows of a Shopify file

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.vendor is not None and not (isinstance(self.vendor, str) and self.vendor.strip()):
            raise CatalogError("Mapping 'vendor' must be text.")


def load_mapping[M: Mapping](path: Path, kind: type[M] = Mapping) -> M:
    try:
        # object_pairs_hook: plain json.load would silently keep the last of two duplicate keys.
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys)
    except OSError as exc:
        raise CatalogError(f"Could not read mapping file '{path}': {exc.strerror}.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CatalogError(f"Mapping file '{path}' is not valid JSON: {exc}.") from exc
    return kind.from_dict(data)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        repeated = [k for k, n in Counter(k for k, _ in pairs).items() if n > 1]
        raise CatalogError(f"The mapping file defines '{repeated[0]}' more than once.")
    return result
