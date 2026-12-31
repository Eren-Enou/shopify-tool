from decimal import Decimal

import pytest

from catalog_intel.mapping import RetailMapping, load_mapping
from catalog_intel.model import CatalogError, Supplier
from catalog_intel.retail import read_retail_prices

ACME = Supplier(1, "acme", "Acme")
MAPPING = RetailMapping(fields={"sku": "SKU", "retail_price": "Price"}, currency="USD")


def test_prices_and_problems(write_csv):
    path = write_csv(
        "SKU,Title,Price\n"
        "00123,Mug,$12.00\n"
        ",No sku,5\n"
        "1.23E+11,Mangled,5\n"
        "A1,Empty,\n"
        "A2,Text,ask\n"
        "A3,Euro,€5\n"
        "A4,Zero,0\n"
        "A5,One,5\n"
        "A5,Two,6\n"
        "A6,Extra, comma,7\n"
    )
    before = path.read_bytes()
    result = read_retail_prices(path, MAPPING, ACME)
    assert (result.prices[0].sku, result.prices[0].price) == ("00123", Decimal("12.00"))
    assert [(i.row_number, i.code.value) for i in result.issues] == [
        (3, "missing_sku"),
        (4, "invalid_sku"),
        (5, "invalid_price"),
        (6, "invalid_price"),
        (7, "invalid_price"),
        (8, "zero_price"),
        (9, "duplicate_sku"),
        (10, "duplicate_sku"),
        (11, "row_shape"),
    ]
    assert len(result.prices) == 10 and result.prices[-1].price is None
    assert path.read_bytes() == before


def test_xlsx_prices_keep_leading_zeros(write_xlsx):
    path = write_xlsx([["SKU", "Price"], ["007", 9.99], [7, 5]], formats={"A3": "000"})
    result = read_retail_prices(path, MAPPING, ACME)
    assert [(p.sku, p.price) for p in result.prices] == [
        ("007", Decimal("9.99")),
        ("007", Decimal("5")),
    ]


def test_wrong_columns_are_refused(write_csv):
    with pytest.raises(CatalogError, match="mapped to 'retail_price'"):
        read_retail_prices(write_csv("SKU,Price\nA,Mug\n"), MAPPING, ACME)
    with pytest.raises(CatalogError, match="'Price' .* was not found"):
        read_retail_prices(write_csv("SKU,MSRP\nA,5\n"), MAPPING, ACME)


def test_retail_mapping_has_its_own_fields(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(MAPPING.to_json())
    assert load_mapping(path, RetailMapping) == MAPPING
    with pytest.raises(CatalogError, match="Unknown mapping option.*vendor"):
        load_mapping(path)
    with pytest.raises(CatalogError, match="must include: retail_price"):
        RetailMapping(fields={"sku": "SKU"}, currency="USD")
