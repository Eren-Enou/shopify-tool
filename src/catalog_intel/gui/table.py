"""Rows, filters and sorting for the results table. No tkinter here, so it is easy to test."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..compare import Change, ProductChange
from ..describe import (
    CHANGE_LABELS,
    CHECK,
    GROUP_LABELS,
    attention,
    attention_text,
    information_changes,
    notes,
    price_rise,
)
from ..pricing import Profitability, currency_unit, round_points
from ..workflow import Results


@dataclass(frozen=True)
class Column:
    key: str
    heading: str
    width: int
    numeric: bool = False
    narrowest: int = 0  # above 0 for a column that follows the width of the window


COLUMNS = (
    Column("sku", "SKU", 80),
    Column("name", "Product", 155, narrowest=105),
    Column("attention", "Needs attention", 225, narrowest=150),
    Column("change", "Change", 100),
    Column("old_cost", "Old cost", 70, True),
    Column("new_cost", "New cost", 70, True),
    Column("cost_change", "Cost change", 82, True),
    Column("retail", "Your price", 75, True),
    Column("old_margin", "Old margin", 76, True),
    Column("new_margin", "Margin", 65, True),
    Column("minimum", "Price for target", 98, True),
)

ALL = "all"
ATTENTION = "attention"
URGENT = "urgent"  # sells below cost or below the target margin
# Shown as large figures above the table: the first six that the results have.
HIGHLIGHTS = (
    ATTENTION,
    "margin:newly_below_target",
    "margin:negative_profit",
    "cost_increase",
    "new",
    "missing",
    "margin:below_target",
    "cost_decrease",
    "margin:cannot_evaluate",
    "needs_review",
)


@dataclass(frozen=True)
class Row:
    key: int
    cells: dict[str, str]
    sort: dict[str, str | Decimal | None]
    filters: frozenset[str]
    search: str
    details: str
    product: ProductChange


@dataclass(frozen=True)
class Filter:
    key: str
    label: str
    count: int


def money(value: Decimal | None, currency: str) -> str:
    """At least the currency's usual decimals, and never fewer than the exact amount has."""
    if value is None:
        return ""
    unit = currency_unit(currency)
    return f"{value.quantize(unit) if value == value.quantize(unit) else value.normalize():,f}"


def percent(fraction: Decimal | None) -> str:
    return "" if fraction is None else f"{round_points(fraction * 100)}%"


def build_rows(results: Results) -> list[Row]:
    margins = results.report.products if results.report else None
    currency = results.comparison.new.currency
    target = results.report.target_margin if results.report else None
    groups: dict[str, set[str]] = {}
    if results.report:
        groups = {k: {p.product.sku for p in v} for k, v in results.report.groups().items()}
    return [
        _row(i, product, margins[i] if margins else None, currency, groups, target)
        for i, product in enumerate(results.comparison.changes)
    ]


def build_filters(rows: list[Row], results: Results) -> tuple[list[Filter], list[Filter]]:
    """Filters for catalog changes and for margins. The second list is empty without margins."""

    def count(key: str, label: str) -> Filter:
        return Filter(key, label, sum(key in r.filters for r in rows))

    changes = [Filter(ALL, "All products", len(rows)), count(ATTENTION, "Needs attention")]
    if results.comparison.old is not None:
        changes += [
            count(c.value, label)
            for c, label in CHANGE_LABELS.items()
            if c is not Change.NO_HISTORY
        ]
    margins = []
    if results.report:
        margins = [
            count(f"margin:{key}", label)
            for key, label in GROUP_LABELS.items()
            # Without an earlier catalog nothing can have become worse or better.
            if results.comparison.old
            or key not in ("newly_below_target", "deteriorated", "improved")
        ]
    return changes, margins


def highlights(filters: list[Filter]) -> list[Filter]:
    found = {f.key: f for f in filters}
    return [found[key] for key in HIGHLIGHTS if key in found][:6]


def visible_rows(
    rows: list[Row], filter_key: str, search: str, sort_key: str, descending: bool
) -> list[Row]:
    wanted = search.casefold().split()
    chosen = [
        r
        for r in rows
        if (filter_key == ALL or filter_key in r.filters) and all(w in r.search for w in wanted)
    ]
    known = [r for r in chosen if r.sort[sort_key] is not None]
    known.sort(key=lambda r: r.sort[sort_key], reverse=descending)
    # Unknown values go last in either direction, so they never look like the lowest.
    return known + [r for r in chosen if r.sort[sort_key] is None]


def _row(
    key: int,
    p: ProductChange,
    m: Profitability | None,
    currency: str,
    groups: dict[str, set[str]],
    target: Decimal | None,
) -> Row:
    name = (p.new_rows or p.old_rows)[0].name or ""
    change = p.cost_change_percent
    figures = {
        "old_cost": p.old_cost,
        "new_cost": p.new_cost,
        "cost_change": p.cost_difference,
        "retail": m.retail_price if m else None,
        "old_margin": m.previous_margin if m else None,
        "new_margin": m.current_margin if m else None,
        "minimum": m.minimum_retail_price if m else None,
    }
    if change is not None:
        cost_change = f"{change:+}%" if change else "0%"
    else:
        cost_change = money(p.cost_difference, currency)
    cells = {
        "sku": p.sku,
        "name": name,
        "attention": attention_text(p, m),
        "change": CHANGE_LABELS[p.change],
        "old_cost": money(figures["old_cost"], currency),
        "new_cost": money(figures["new_cost"], currency),
        "cost_change": cost_change,
        "retail": money(figures["retail"], currency),
        "old_margin": percent(figures["old_margin"]),
        "new_margin": percent(figures["new_margin"]),
        "minimum": money(figures["minimum"], currency),
    }
    text = ("sku", "name", "change")
    why = attention(p, m)
    # Sort by the shown percentage, or the biggest price would beat the biggest change.
    sort = {**{k: cells[k].casefold() for k in text}, **figures, "cost_change": change}
    sort["attention"] = Decimal(why[0][0]) if why else None  # most urgent first
    filters = {p.change.value} | {f"margin:{g}" for g, skus in groups.items() if p.sku in skus}
    if why:
        filters |= {ATTENTION, URGENT} if why[0][0] < 3 else {ATTENTION}
    return Row(
        key,
        cells,
        sort,
        frozenset(filters),
        f"{p.sku} {name}".casefold(),
        _details(p, m, name, currency, target),
        p,
    )


def _details(
    p: ProductChange, m: Profitability | None, name: str, currency: str, target: Decimal | None
) -> str:
    lines = [f"{p.sku}   {name}".rstrip()]
    # Data to be checked is explained in full by the notes below.
    if why := [text for urgency, text in attention(p, m) if urgency < CHECK]:
        lines.append(f"Needs attention: {'; '.join(why)}")
    if p.cost_difference:
        lines.append(
            f"Cost: {money(p.old_cost, currency)} to {money(p.new_cost, currency)} {currency} "
            f"({'+' if p.cost_difference > 0 else ''}{money(p.cost_difference, currency)})"
        )
    if m and m.current_profit is not None:
        before = (
            "" if m.previous_profit is None else f"{money(m.previous_profit, currency)} before, "
        )
        lines.append(
            f"Gross profit per unit at your price: {before}{money(m.current_profit, currency)} now"
        )
    if m and target is not None and m.minimum_retail_price is not None:
        # The whole sum, so that a merchant can check it with a calculator.
        cost, price = money(p.new_cost, currency), money(m.minimum_retail_price, currency)
        share = f"{(target * 100).normalize():f}%"
        lines.append(f"Price for target: {cost} / (100% - {share}) = {price}, rounded up")
    if rise := price_rise(m):
        lines.append(
            f"To reach your target, raise your price by {money(rise, currency)}, from "
            f"{money(m.retail_price, currency)} to {money(m.minimum_retail_price, currency)}."
        )
    lines += [*information_changes(p), *notes(p, m)]
    places = []
    for rows, label in ((p.old_rows, "earlier"), (p.new_rows, "latest")):
        if rows:
            numbers = ", ".join(str(r.row_number) for r in rows)
            places.append(f"row{'s' if len(rows) > 1 else ''} {numbers} of the {label} file")
    lines.append(f"Found on {' and '.join(places)}.")
    return "\n".join(lines)
