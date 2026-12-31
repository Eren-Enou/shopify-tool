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
NEXT_CATALOG = "harbor-pine_2027-01.csv"  # left for the viewer to import
PRICES = "juniper-lane_shopify_products.csv"
VENDOR = "Harbor & Pine"  # as the shop calls the supplier in Shopify
FIELDS = {
    "sku": "Item Number",
    "cost": "Your Cost",
    "name": "Description",
    "barcode": "UPC",
    "category": "Department",
}


# Shown one at a time while the demonstration is open. tests/test_demo.py checks the figures.
TIPS = (
    "Harbor & Pine sent a new price list without saying what changed. 12 products need attention, "
    "the most urgent first. Choose one to see why.",
    "Choose the figure 'Newly below target'. These 6 products made at least 40% before the cost "
    "went up. For two tea towels, 5% was enough.",
    "Choose Soy Candle, Cedar. The details below the table show the sum: 9.95 / (100% - 40%) = "
    "16.59, the lowest price that keeps the target margin.",
    "Now choose 'Import catalog' and pick harbor-pine_2027-01.csv. The columns are remembered, so "
    "you only review and import. The January list is then compared with December.",
    "Choose 'Export to Excel'. The report has exactly the products you see, with reasons and "
    "prices, ready to send to someone.",
    "That is all. Close the demonstration and add your first supplier. An old and a new price list "
    "from the same supplier are enough to start.",
)


def demo_folder() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "Demo files"
    return Path(__file__).parents[2] / "examples" / "demo"


def create(path: Path, folder: Path | None = None) -> None:
    """Write a new demonstration history to `path`, replacing an earlier one."""
    folder = folder or demo_folder()
    missing = [name for name in (*CATALOGS, NEXT_CATALOG, PRICES) if not (folder / name).is_file()]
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
