import json
from dataclasses import replace
from decimal import Decimal as D

import pytest

from catalog_intel.compare import Change, compare
from catalog_intel.model import (
    CatalogError,
    CatalogRecord,
    RetailPrice,
    RetailPriceList,
    Snapshot,
    Supplier,
)
from catalog_intel.pricing import analyze, minimum_retail_price, parse_target_margin

ACME = Supplier(1, "acme", "Acme")


def snap(id, *rows, currency="USD"):
    records = tuple(
        CatalogRecord(n, sku, None if cost is None else D(cost), msrp=D("99"))
        for n, (sku, cost) in enumerate(rows, start=2)
    )
    fields = ("sku", "cost", "msrp")
    return Snapshot(id, ACME, "t", "f.csv", "h", currency, fields, len(records), records)


def retail(*rows, currency="USD", supplier=ACME):
    prices = tuple(
        RetailPrice(n, sku, None if price is None else D(price))
        for n, (sku, price) in enumerate(rows, start=2)
    )
    return RetailPriceList(supplier, "r.csv", "h", currency, prices, ())


def one(old, new, price, target="0.4"):
    """Analyze a single product 'a'. None leaves it out; a tuple gives several rows."""

    def rows(value):
        if value is None:
            return []
        return [("a", v) for v in (value if isinstance(value, tuple) else (value,))]

    report = analyze(
        compare(snap(1, *rows(old), ("z", "1")), snap(2, *rows(new), ("z", "1"))),
        retail(*rows(price), ("z", "10")),
        D(target),
    )
    return next(p for p in report.products if p.product.sku == "a")


def groups(item):
    report = analyze(compare(snap(1, ("z", "1")), snap(2, ("z", "1"))), retail(("z", "9")), D(0))
    return {k for k, v in replace(report, products=(item,)).groups().items() if v}


def test_all_figures():
    item = one("4.50", "4.95", "8.00")
    assert item.product.change is Change.COST_INCREASE
    assert (item.product.cost_difference, item.product.cost_change_percent) == (D(".45"), D("10"))
    assert (item.previous_profit, item.current_profit) == (D("3.50"), D("3.05"))
    assert (item.previous_margin, item.current_margin) == (D("0.4375"), D("0.38125"))
    assert item.margin_deterioration_points == D("5.625")
    assert item.minimum_retail_price == D("8.25")
    assert (item.status, item.trend, item.newly_below_target) == (
        "below_target",
        "deteriorated",
        True,
    )
    assert groups(item) == {"newly_below_target", "below_target", "deteriorated"}


def test_improvement_and_already_below():
    item = one("9", "8", "10")
    assert (item.status, item.trend, item.newly_below_target) == ("below_target", "improved", False)
    assert item.margin_deterioration_points == D("-10")


def test_negative_profit():
    item = one("5", "12", "10")
    assert (item.current_profit, item.current_margin) == (D("-2"), D("-0.2"))
    assert "negative_profit" in groups(item)
    # Selling exactly at cost is not a loss.
    assert "negative_profit" not in groups(one("5", "10", "10"))


def test_exact_target_boundary():
    assert one("5", "6", "10").status == "on_target"
    assert one("5", "6.0001", "10").newly_below_target
    assert one("6", "6.01", "10").newly_below_target  # previously exactly on target
    # 0.29 / 0.87 is one third, which a rounded margin would misjudge.
    just_under, just_over = "0." + "3" * 30, "0." + "3" * 29 + "4"
    assert one("0.58", "0.58", "0.87", just_under).status == "on_target"
    assert one("0.58", "0.58", "0.87", just_over).status == "below_target"


@pytest.mark.parametrize(
    ("cost", "target", "currency", "expected"),
    [
        ("6", "0.4", "USD", "10.00"),
        ("6.80", "0.4", "USD", "11.34"),  # 11.3333...
        ("6.0001", "0.4", "USD", "10.01"),
        ("600", "0.4", "JPY", "1000"),
        ("601", "0.4", "JPY", "1002"),
        ("6.8", "0.4", "KWD", "11.334"),
        ("6.801", "0", "USD", "6.81"),
    ],
)
def test_minimum_price_rounds_up(cost, target, currency, expected):
    assert str(minimum_retail_price(D(cost), D(target), currency)) == expected


def test_minimum_price_is_the_lowest_that_meets_the_target():
    for cents in range(1, 2000, 7):
        for percent in (1, 33, 40, 55, 99):
            cost, target = D(cents) / 100, D(percent) / 100
            price = minimum_retail_price(cost, target, "USD")
            assert price - cost >= target * price
            lower = price - D("0.01")
            assert lower - cost < target * lower or lower == 0


@pytest.mark.parametrize(
    ("old", "new", "price", "status", "reason"),
    [
        ("1", "1", None, "unknown", "no retail price"),
        ("1", "1", (None,), "unknown", "retail price is not usable"),
        ("1", "1", "0", "unknown", "retail price is zero"),
        ("1", (None,), "5", "unknown", "latest catalog has no usable cost"),
        ("1", "0", "5", "needs_review", "cost in the latest catalog is zero"),
        ("1", ("1", "2"), "5", "needs_review", "2 times in the latest catalog"),
        ("1", "1", ("5", "6"), "needs_review", "2 times in the retail prices"),
        ("1", "1", ("5", "5"), "needs_review", "2 times in the retail prices"),
        ("1", None, "5", "not_in_latest", None),
    ],
)
def test_incomplete_data_gives_no_current_figures(old, new, price, status, reason):
    item = one(old, new, price)
    assert item.status == status and item.trend == "unknown"
    assert item.current_profit is None and item.current_margin is None
    assert item.margin_deterioration_points is None and not item.newly_below_target
    assert any(reason in r for r in item.reasons) if reason else item.reasons == ()
    expected = "not_in_latest" if status == "not_in_latest" else "cannot_evaluate"
    assert groups(item) == {expected}


@pytest.mark.parametrize("old", [None, (None,), "0", ("1", "2")])
def test_unusable_previous_cost_only_hides_the_trend(old):
    item = one(old, "9", "10")
    assert (item.status, item.trend, item.newly_below_target) == ("below_target", "unknown", False)
    assert item.current_margin == D("0.1") and item.previous_margin is None
    assert bool(item.reasons) == (old is not None)


def test_new_product_without_retail_price_still_gets_a_minimum_price():
    item = one(None, "6", None)
    assert (item.product.change, item.status) == (Change.NEW, "unknown")
    assert item.minimum_retail_price == D("10.00")


def test_skus_match_exactly_and_msrp_is_never_used():
    comparison = compare(snap(1, ("00123", "1")), snap(2, ("00123", "1")))
    report = analyze(comparison, retail(("123", "5"), ("x", "5")), D("0.4"))
    assert report.products[0].status == "unknown"
    assert report.products[0].retail_price is None
    assert "similar SKU found: 123" in report.products[0].reasons[0]
    assert report.unmatched_retail_skus == ("123", "x")


def test_mismatched_inputs_are_refused():
    comparison = compare(snap(1, ("a", "1")), snap(2, ("a", "1")))
    with pytest.raises(CatalogError, match="in CAD but the catalogs are in USD"):
        analyze(comparison, retail(("a", "5"), currency="CAD"), D("0.4"))
    with pytest.raises(CatalogError, match="different supplier"):
        analyze(comparison, retail(("a", "5"), supplier=Supplier(2, "b", "B")), D("0.4"))
    with pytest.raises(CatalogError, match="below 100%"):
        analyze(comparison, retail(("a", "5")), D("1"))


def test_target_margin_input():
    assert parse_target_margin("40") == parse_target_margin(" 40% ") == D("0.4")
    assert parse_target_margin("0") == 0
    for text, message in (
        ("0.4", "use 40 for 40%"),
        ("100", "below 100%"),
        ("-5", "at least 0%"),
        ("lots", "not a percentage"),
        ("NaN", "not a percentage"),
    ):
        with pytest.raises(CatalogError, match=message):
            parse_target_margin(text)


def test_dict_form_uses_null_for_unknown():
    comparison = compare(snap(1, ("a", "1"), ("b", "1")), snap(2, ("a", "2"), ("b", "1")))
    data = json.loads(json.dumps(analyze(comparison, retail(("a", "3")), D("0.4")).to_dict()))
    a, b = data["profitability"]["products"]
    assert a["current_gross_margin_percent"] == "33.33"
    assert a["margin_deterioration_points"] == "33.33"
    assert (a["comparison_status"], a["margin_status"]) == ("cost_increase", "below_target")
    assert b["current_gross_profit"] is None and b["margin_status"] == "unknown"
    assert data["comparison"]["counts"]["cost_increase"] == 1
