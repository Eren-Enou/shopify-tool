"""The demonstration: synthetic files, and a ready-made history made from them."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

from .ingest import read_table
from .mapping import Mapping, RetailMapping
from .model import CatalogError
from .normalize import normalize
from .shopify import price_columns
from .store import RetailSettings, Store

SUPPLIER = "Harbor & Pine Supply"
CATALOGS = ("harbor-pine_2026-09.csv", "harbor-pine_2026-12.xlsx")
PRICES = "juniper-lane_shopify_products.csv"
VENDOR = "Harbor & Pine"  # as the shop calls the supplier in Shopify
FIELDS = {
    "sku": "Item Number",
    "cost": "Your Cost",
    "name": "Description",
    "barcode": "UPC",
    "category": "Department",
}


def demo_folder() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "Demo files"
    return Path(__file__).parents[2] / "examples" / "demo"


def create(path: Path, folder: Path | None = None) -> None:
    """Write a new demonstration history to `path`, replacing an earlier one."""
    folder = folder or demo_folder()
    missing = [name for name in (*CATALOGS, PRICES) if not (folder / name).is_file()]
    if missing:
        raise CatalogError(f"The demonstration files were not found in '{folder}'.")
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise CatalogError("The demonstration is already open in another window.") from exc
    mapping = Mapping(FIELDS, "USD")
    with Store(path) as store:
        supplier = store.add_supplier("harbor-pine", SUPPLIER)
        for name in CATALOGS:
            table = read_table(folder / name, mapping)
            catalog = normalize(table, mapping)
            store.add_snapshot(supplier, name, table.sha256, mapping, catalog)
        store.save_profile(supplier, mapping)
        headers = read_table(folder / PRICES, mapping.layout).headers
        prices = RetailMapping(price_columns(headers), "USD", vendor=VENDOR)
        settings = RetailSettings(prices, str(folder / PRICES), Decimal("0.4"))
        store.save_retail_settings(supplier, settings)
