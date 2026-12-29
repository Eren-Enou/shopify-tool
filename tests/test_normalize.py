from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from catalog_intel.ingest import read_table
from catalog_intel.model import CatalogError
from catalog_intel.normalize import normalize, parse_money


def load(path, mapping):
    return normalize(read_table(path, mapping), mapping)


def codes(catalog):
    return [(i.row_number, i.code.value) for i in catalog.issues]


@pytest.mark.parametrize(
    ("text", "separator", "expected"),
    [
        ("12.50", ".", "12.50"),
        ("$1,234.56", ".", "1234.56"),
        ("USD 5", ".", "5"),
        ("5 usd", ".", "5"),
        (".99", ".", "0.99"),
        ("1.234,56", ",", "1234.56"),
        ("0.1234", ".", "0.1234"),
        ("1 234,50", ",", "1234.50"),
        ("$1\u00a0234\u202f567.5", ".", "1234567.5"),
    ],
)
def test_parse_money(text, separator, expected):
    assert parse_money(text, "USD", separator) == Decimal(expected)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("12,50", "not a valid amount"),
        ("1.2.3", "not a valid amount"),
        (".", "not a valid amount"),
        ("-4", "negative"),
        ("-$4", "negative"),
        ("€4", "currency"),
        ("4 EUR", "currency"),
        ("call us", "recognizable"),
        ("NaN", "recognizable"),
        ("1e5", "recognizable|currency"),
        ("4-5", "recognizable"),
        ("12 34", "recognizable"),
        ("1234 567", "recognizable"),
        ("1.5 234", "recognizable"),
        ("1 234,567", "not a valid amount"),
        ("", "recognizable"),
        ("٤", "not a valid amount"),
    ],
)
def test_parse_money_rejects(text, message):
    with pytest.raises(ValueError, match=message):
        parse_money(text, "USD", ".")


def test_bad_rows_are_kept_and_reported(write_csv, mapping):
    catalog = load(
        write_csv(
            "SKU,Name,Cost\n"
            "0010,Good,1.00\n"
            ",No sku,2.00\n"
            "A1,No cost,\n"
            "A2,Bad cost,TBC\n"
            "A3,Extra, comma,3.00\n"
            "1.23E+11,Mangled,4.00\n"
            "A4,Free,0\n"
            "A5\n"
        ),
        mapping,
    )
    assert codes(catalog) == [
        (3, "missing_sku"),
        (4, "invalid_cost"),
        (5, "invalid_cost"),
        (6, "row_shape"),
        (7, "invalid_sku"),
        (8, "zero_cost"),
        (9, "invalid_cost"),
    ]
    assert len(catalog.records) == 8
    assert catalog.records[0].sku == "0010"
    assert catalog.records[4].sku == "A3" and catalog.records[4].cost is None
    assert catalog.records[4].raw == ("A3", "Extra", " comma", "3.00")


def test_duplicates_are_all_flagged_and_kept(write_csv, mapping):
    catalog = load(write_csv("SKU,Name,Cost\nA,x,1\nB,x,1\n A ,y,2\n"), mapping)
    assert codes(catalog) == [(2, "duplicate_sku"), (4, "duplicate_sku")]
    assert [r.sku for r in catalog.records] == ["A", "B", "A"]


def test_similar_skus_stay_separate(write_csv, mapping):
    catalog = load(write_csv("SKU,Name,Cost\n007,x,1\n7,x,1\nab,x,1\nAB,x,1\n"), mapping)
    assert codes(catalog) == [(3, "similar_sku"), (5, "similar_sku")]
    assert len({r.sku for r in catalog.records}) == 4


def test_xlsx_identifier_problems(write_xlsx, mapping):
    catalog = load(
        write_xlsx(
            [
                ["SKU", "Name", "Cost"],
                [123, "number", 1],
                [date(2026, 3, 1), "date", 1],
                [1.5, "fraction", 1],
                [1234567890123456789, "too long", 1],
                ["#N/A", "error", 1],
                ["OK", "formula cost", "=A1"],
            ]
        ),
        mapping,
    )
    assert codes(catalog) == [
        (2, "numeric_sku"),
        (3, "invalid_sku"),
        (4, "invalid_sku"),
        (5, "invalid_sku"),
        (6, "invalid_sku"),
        (7, "invalid_cost"),
    ]


def test_numeric_cells_ignore_the_text_decimal_separator(write_xlsx, mapping):
    path = write_xlsx([["SKU", "Name", "Cost"], ["A", "x", 1.234], ["B", "x", "1,50"]])
    catalog = load(path, replace(mapping, decimal_separator=","))
    assert [r.cost for r in catalog.records] == [Decimal("1.234"), Decimal("1.50")]


def test_wholly_unusable_column_is_refused(write_csv, mapping):
    with pytest.raises(CatalogError, match="mapped to 'cost'"):
        load(write_csv("SKU,Name,Cost\nA,x,big\nB,x,small\n"), mapping)
    with pytest.raises(CatalogError, match="mapped to 'sku'"):
        load(write_csv("SKU,Name,Cost\n,x,1\n"), mapping)
