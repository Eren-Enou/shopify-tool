"""Recognizes Shopify's product CSV, so that an exported file can serve as a retail price list.

Column names from Shopify's documentation, read on 2026-12-29:
https://help.shopify.com/en/manual/products/import-export/using-csv and the template linked there
use the first set; https://help.shopify.com/en/manual/products/import-export/common-import-issues
shows the older second set. The file is only read: nothing here writes for Shopify.
"""

from __future__ import annotations

from collections.abc import Sequence

HANDLES = ("url handle", "handle")
# Product handle, variant SKU, variant price
COLUMN_SETS = (("url handle", "sku", "price"), ("handle", "variant sku", "variant price"))
FIRST_OPTION = "option1 value"
VENDOR = "vendor"


def price_columns(headers: Sequence[str]) -> dict[str, str] | None:
    """The retail mapping fields of a Shopify product CSV, or None for any other file."""
    names = [h.casefold() for h in headers]
    for wanted in COLUMN_SETS:
        if all(names.count(name) == 1 for name in wanted) and FIRST_OPTION in names:
            _, sku, price = (headers[names.index(name)] for name in wanted)
            return {"sku": sku, "retail_price": price}
    return None


def row_vendors(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str | None] | None:
    """The vendor of each row, or None for a file that does not name vendors.

    Only the first row of a product names its vendor. The rows of its other variants repeat the
    handle and leave the vendor blank.
    """
    names = [h.casefold() for h in headers]
    if price_columns(headers) is None or names.count(VENDOR) != 1:
        return None
    vendor = names.index(VENDOR)
    handle = next(names.index(h) for h in HANDLES if h in names)

    def value(row: Sequence[str], index: int) -> str:
        return row[index].strip() if index < len(row) else ""

    known: dict[str, str] = {}
    for row in rows:
        if value(row, handle) and value(row, vendor):
            known.setdefault(value(row, handle), value(row, vendor))
    return [value(row, vendor) or known.get(value(row, handle)) for row in rows]


def picture_row(headers: Sequence[str], values: Sequence[str]) -> bool:
    """True for a row that only adds a picture to the product above it, so it has no variant.

    A variant without a SKU still has a price or an option value. Those rows are not skipped.
    """
    columns = price_columns(headers)
    if columns is None:
        return False
    filled = {h.casefold() for h, v in zip(headers, values, strict=False) if v.strip()}
    variant = {FIRST_OPTION, *(c.casefold() for c in columns.values())}
    return bool(filled & set(HANDLES)) and not filled & variant
