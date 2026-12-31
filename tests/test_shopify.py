"""Shopify product CSV files as a source of retail prices. All products here are made up."""

from decimal import Decimal as D

import pytest

from catalog_intel import shopify
from catalog_intel.mapping import RetailMapping
from catalog_intel.model import CatalogError, Supplier
from catalog_intel.retail import read_retail_prices

ACME = Supplier(1, "acme", "Acme")
CURRENT = (
    "Title,URL handle,Description,Vendor,Status,SKU,Option1 name,Option1 value,Price,"
    "Compare-at price,Cost per item,Product image URL,Image position,Price / International\n"
)
OLDER = (
    "Title,Handle,Body (HTML),Vendor,Status,Variant SKU,Option1 Name,Option1 Value,Variant Price,"
    "Variant Compare At Price,Cost per item,Image Src,Image Position,Price / International\n"
)
ROWS = (
    'Mug,mug,"<p>Big, ""blue""\nmug</p>",Acme,active,00123,Color,Blue,12.00,15.00,4,u,1,14\n'
    ",mug,,,,00124,,Red,13.50,,4,,,\n"  # another variant
    ",mug,,,,,,,,,,u2,2,\n"  # another picture
    "Bowl,bowl,,Acme,draft,,Title,Default Title,9.00,,,,,\n"  # no SKU
    "Lamp,lamp,,Other,active,L-1,Size,S,20.00,,,,,\n"
    ",lamp,,,,L-1,,M,25.00,,,,,\n"  # one SKU on two variants
    ",lamp,,,,'0099,,L,30.00,,,,,\n"
    ",lamp,,,,L-2,,XL,,,,,,\n"  # no price
)


@pytest.mark.parametrize("header", [CURRENT, OLDER])
def test_prices_of_variants(write_csv, header):
    path = write_csv(header + ROWS)
    before = path.read_bytes()
    fields = shopify.price_columns(header.strip().split(","))
    prices = read_retail_prices(path, RetailMapping(fields, "USD"), ACME)
    assert [(p.sku, p.price) for p in prices.prices] == [
        ("00123", D("12.00")),
        ("00124", D("13.50")),
        (None, D("9.00")),
        ("L-1", D("20.00")),
        ("L-1", D("25.00")),
        ("'0099", D("30.00")),
        ("L-2", None),
    ]
    assert prices.picture_rows == 1
    assert [i.code.value for i in prices.issues] == [
        "missing_sku",
        "duplicate_sku",
        "duplicate_sku",
        "invalid_price",
    ]
    assert path.read_bytes() == before


def test_one_vendor_of_a_shopify_file(write_csv):
    path = write_csv(CURRENT + ROWS + ",nobody,,,,X-1,,S,5.00,,,,,\n")
    fields = shopify.price_columns(CURRENT.strip().split(","))
    prices = read_retail_prices(path, RetailMapping(fields, "USD", vendor="Acme"), ACME)
    # Variants belong to the vendor named on the first row of their product.
    assert [p.sku for p in prices.prices] == ["00123", "00124", None]
    assert prices.vendors == ("Acme", "Other") and prices.vendor == "Acme"
    assert (prices.other_vendor_rows, prices.picture_rows) == (4, 1)
    # A row without any vendor is reported, not dropped in silence.
    assert [i.code.value for i in prices.issues] == ["missing_sku", "no_vendor"]
    with pytest.raises(CatalogError, match="no products of the vendor 'Gone'"):
        read_retail_prices(path, RetailMapping(fields, "USD", vendor="Gone"), ACME)
    assert read_retail_prices(path, RetailMapping(fields, "USD"), ACME).other_vendor_rows == 0


def test_only_shopify_files_are_recognized():
    assert shopify.price_columns(["SKU", "Title", "Price"]) is None
    assert shopify.price_columns(["URL handle", "SKU", "Price", "SKU", "Option1 value"]) is None
    # Columns of the two versions are never mixed.
    assert shopify.price_columns(["Handle", "SKU", "Price", "Option1 value"]) is None
    assert not shopify.picture_row(["SKU", "Price"], ["", ""])


def test_a_row_with_anything_about_a_variant_is_kept():
    headers = CURRENT.strip().split(",")
    row = dict.fromkeys(headers, "")
    assert shopify.picture_row(headers, list((row | {"URL handle": "mug"}).values()))
    for extra in ({"SKU": "A"}, {"Price": "1"}, {"Option1 value": "Red"}):
        assert not shopify.picture_row(headers, list((row | {"URL handle": "m"} | extra).values()))
    assert not shopify.picture_row(headers, list(row.values()))
