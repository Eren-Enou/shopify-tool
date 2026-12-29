"""Rows, filters and sorting for the results table. No tkinter here, so it is easy to test."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..compare import Change, ProductChange
from ..describe import CHANGE_LABELS, GROUP_LABELS, MARGIN_LABELS, information_changes, notes
from ..pricing import Profitability, currency_unit, round_points
from ..workflow import Results


@dataclass(frozen=True)
class Column:
    key: str
    heading: str
    width: int
    numeric: bool = False


COLUMNS = (
    Column("sku", "SKU", 90),
    Column("name", "Product", 170),
    Column("change", "Change", 115),
    Column("old_cost", "Old cost", 70, True),
    Column("new_cost", "New cost", 70, True),
    Column("cost_change", "Cost change", 85, True),
    Column("retail", "Your price", 75, True),
    Column("old_margin", "Old margin", 80, True),
    Column("new_margin", "Margin", 65, True),
    Column("margin_status", "Margin check", 115),
    Column("minimum", "Price for target", 100, True),
)

ALL = "all"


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
    groups: dict[str, set[str]] = {}
    if results.report:
        groups = {k: {p.product.sku for p in v} for k, v in results.report.groups().items()}
    return [
        _row(i, product, margins[i] if margins else None, currency, groups)
        for i, product in enumerate(results.comparison.changes)
    ]


def build_filters(rows: list[Row], results: Results) -> tuple[list[Filter], list[Filter]]:
    """Filters for catalog changes and for margins. The second list is empty without margins."""

    def count(key: str, label: str) -> Filter:
        return Filter(key, label, sum(key in r.filters for r in rows))

    changes = [Filter(ALL, "All products", len(rows))]
    if results.comparison.old is not None:
        changes += [
            count(c.value, label)
            for c, label in CHANGE_LABELS.items()
            if c is not Change.NO_HISTORY
        ]
    margins = []
    if results.report:
        margins = [count(f"margin:{key}", label) for key, label in GROUP_LABELS.items()]
    return changes, margins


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
    key: int, p: ProductChange, m: Profitability | None, currency: str, groups: dict[str, set[str]]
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
        "change": CHANGE_LABELS[p.change],
        "old_cost": money(figures["old_cost"], currency),
        "new_cost": money(figures["new_cost"], currency),
        "cost_change": cost_change,
        "retail": money(figures["retail"], currency),
        "old_margin": percent(figures["old_margin"]),
        "new_margin": percent(figures["new_margin"]),
        "margin_status": MARGIN_LABELS[m.status] if m else "",
        "minimum": money(figures["minimum"], currency),
    }
    text = ("sku", "name", "change", "margin_status")
    # Sort by the shown percentage, or the biggest price would beat the biggest change.
    sort = {**{k: cells[k].casefold() for k in text}, **figures, "cost_change": change}
    filters = {p.change.value} | {f"margin:{g}" for g, skus in groups.items() if p.sku in skus}
    return Row(
        key,
        cells,
        sort,
        frozenset(filters),
        f"{p.sku} {name}".casefold(),
        _details(p, m, name, currency),
        p,
    )


def _details(p: ProductChange, m: Profitability | None, name: str, currency: str) -> str:
    lines = [f"{p.sku}   {name}".rstrip()]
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
    lines += [*information_changes(p), *notes(p, m)]
    for rows, label in ((p.old_rows, "earlier"), (p.new_rows, "latest")):
        if rows:
            numbers = ", ".join(str(r.row_number) for r in rows)
            lines.append(f"Row {numbers} in the {label} file.")
    return "\n".join(lines)
