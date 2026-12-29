"""Read a merchant's current selling prices for one supplier's products."""

from __future__ import annotations

from pathlib import Path

from . import shopify
from .ingest import BLANK, read_table
from .mapping import RetailMapping
from .model import CatalogError, Issue, RetailPrice, RetailPriceList, Supplier
from .normalize import check_repeated_skus, has_extra_values, read_money, read_sku


def read_retail_prices(path: Path, mapping: RetailMapping, supplier: Supplier) -> RetailPriceList:
    table = read_table(path, mapping)
    columns = mapping.resolve(table.headers)
    issues = list(table.issues)
    prices = []
    pictures = 0
    for row in table.rows:
        if shopify.picture_row(table.headers, [c.text for c in row.cells]):
            pictures += 1
            continue

        def report(code, severity, message, field=None, number=row.number):
            issues.append(Issue(code, severity, message, number, field))

        sku_cell, price_cell = (
            row.cells[columns[f]] if columns[f] < len(row.cells) else BLANK
            for f in ("sku", "retail_price")
        )
        sku = read_sku(sku_cell, report)
        price = None
        if not has_extra_values(row, len(table.headers), report):
            price = read_money(price_cell, "retail_price", mapping, report)
        prices.append(RetailPrice(row.number, sku, price))

    if not any(p.sku for p in prices):
        raise CatalogError("No row has a usable SKU. Check which column is mapped to 'sku'.")
    if not any(p.price is not None for p in prices):
        raise CatalogError(
            "No row has a usable retail price. Check which column is mapped to 'retail_price' "
            f"and that the decimal separator is '{mapping.decimal_separator}'."
        )
    check_repeated_skus(prices, issues)
    issues.sort(key=lambda i: i.row_number or 0)
    return RetailPriceList(
        supplier,
        table.source_name,
        table.sha256,
        mapping.currency,
        tuple(prices),
        tuple(issues),
        pictures,
    )
