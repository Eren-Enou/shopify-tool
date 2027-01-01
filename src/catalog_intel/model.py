"""Canonical supplier catalog data model, shared by every other module."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

REQUIRED_FIELDS = ("sku", "cost")
INFO_FIELDS = ("name", "barcode", "brand", "category", "description", "msrp")
CANONICAL_FIELDS = REQUIRED_FIELDS + INFO_FIELDS
# A column that is not kept as such: how many units the cost is for, when it is for a whole case.
UNITS = "units"


class CatalogError(Exception):
    """A problem the user can fix. The message is safe to show as-is."""


class Severity(StrEnum):
    ERROR = "error"  # the affected value could not be used
    WARNING = "warning"  # the value was used but deserves a look


class IssueCode(StrEnum):
    ROW_SHAPE = "row_shape"
    MISSING_SKU = "missing_sku"
    INVALID_SKU = "invalid_sku"
    DUPLICATE_SKU = "duplicate_sku"
    SIMILAR_SKU = "similar_sku"
    NUMERIC_SKU = "numeric_sku"
    INVALID_COST = "invalid_cost"
    INVALID_UNITS = "invalid_units"
    ZERO_COST = "zero_cost"
    INVALID_PRICE = "invalid_price"
    ZERO_PRICE = "zero_price"
    INVALID_VALUE = "invalid_value"
    NO_VENDOR = "no_vendor"
    ENCODING = "encoding"


@dataclass(frozen=True)
class Issue:
    code: IssueCode
    severity: Severity
    message: str
    row_number: int | None = None  # row in the source file; None = whole file
    field: str | None = None


@dataclass(frozen=True)
class CatalogRecord:
    """One source row. Rows with problems are kept, with unusable values set to None."""

    row_number: int
    sku: str | None
    cost: Decimal | None  # of one unit, if the mapping names a column with the units per case
    name: str | None = None
    barcode: str | None = None
    brand: str | None = None
    category: str | None = None
    description: str | None = None
    msrp: Decimal | None = None
    raw: tuple[str, ...] = ()  # original cells, aligned with NormalizedCatalog.headers


@dataclass(frozen=True)
class NormalizedCatalog:
    headers: tuple[str, ...]
    records: tuple[CatalogRecord, ...]
    issues: tuple[Issue, ...]
    blank_rows: int = 0


@dataclass(frozen=True)
class Supplier:
    id: int
    code: str
    name: str


@dataclass(frozen=True)
class RetailPrice:
    """One row of a merchant's price file. Unusable values are None."""

    row_number: int
    sku: str | None
    price: Decimal | None


@dataclass(frozen=True)
class RetailPriceList:
    """What the merchant charges for one supplier's products. Not the supplier's MSRP."""

    supplier: Supplier
    source_name: str
    source_sha256: str
    currency: str
    prices: tuple[RetailPrice, ...]
    issues: tuple[Issue, ...]
    picture_rows: int = 0  # rows of a Shopify file that hold a picture and no variant
    vendors: tuple[str, ...] = ()  # all vendors a Shopify file names
    vendor: str | None = None  # the only vendor whose prices were used, if one was chosen
    other_vendor_rows: int = 0


@dataclass(frozen=True)
class Snapshot:
    id: int
    supplier: Supplier
    imported_at: str
    source_name: str
    source_sha256: str
    currency: str
    mapped_fields: tuple[str, ...]
    record_count: int
    records: tuple[CatalogRecord, ...] = field(default=(), repr=False)
    archived_at: str | None = None  # left out of comparisons since then
