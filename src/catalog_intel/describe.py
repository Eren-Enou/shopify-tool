"""Plain wording for results, shared by the desktop interface and the exported report."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .compare import Change, Comparison, ProductChange
from .pricing import MarginStatus, Profitability, ProfitabilityReport

# A supplier raising a cost by this much deserves a look even while the margin holds.
LARGE_COST_INCREASE = Decimal(10)  # percent
CHECK = 5  # the urgency of data that has to be checked
# So many products sold below cost are rather a sign that the cost is for a whole case.
MANY_BELOW_COST = 5

CHANGE_LABELS = {
    Change.NEW: "New",
    Change.MISSING: "Not in latest file",
    Change.COST_INCREASE: "Cost up",
    Change.COST_DECREASE: "Cost down",
    Change.INFO_CHANGED: "Details changed",
    Change.NEEDS_REVIEW: "Needs review",
    Change.UNCHANGED: "No change",
    Change.NO_HISTORY: "First catalog",
}
MARGIN_LABELS = {
    MarginStatus.ON_TARGET: "On target",
    MarginStatus.BELOW_TARGET: "Below target",
    MarginStatus.UNKNOWN: "Unknown",
    MarginStatus.NEEDS_REVIEW: "Needs review",
    MarginStatus.NOT_IN_LATEST: "Not in latest file",
}
GROUP_LABELS = {
    "newly_below_target": "Newly below target",
    "below_target": "All below target",
    "negative_profit": "Sold below cost",
    "deteriorated": "Profit per unit down",
    "improved": "Profit per unit up",
    "cannot_evaluate": "Margin unknown",
}
UNIT_COST_NOTE = "For one unit: the cost in the file divided by the units per case."
FIELD_LABELS = {
    "name": "Product name",
    "barcode": "Barcode",
    "brand": "Brand",
    "category": "Category",
    "description": "Description",
    "msrp": "Supplier list price (MSRP)",
}


def cautions(comparison: Comparison, report: ProfitabilityReport | None) -> list[str]:
    """What could make the results as a whole misleading."""
    found = []
    counts = comparison.counts()
    missing, new = counts[Change.MISSING.value], counts[Change.NEW.value]
    listed_before, listed_now = len(comparison.changes) - new, len(comparison.changes) - missing
    unreadable = sum(r.sku is None for r in comparison.new.records)
    if comparison.latest_incomplete and comparison.earlier_incomplete:
        found.append(
            f"The two files have few products in common: {missing:,} of {listed_before:,} earlier "
            f"products are not in the latest file, and {new:,} of {listed_now:,} are new. The "
            "supplier may have changed how it writes SKUs, or one file may be for something else."
        )
    elif comparison.latest_incomplete:
        found.append(
            f"The latest file may be incomplete: {missing:,} of {listed_before:,} earlier products "
            "are not in it. They are not counted as needing attention, and changes to them cannot "
            "be seen. Ask the supplier for the full list."
        )
    elif comparison.earlier_incomplete:
        found.append(
            f"The earlier file may be incomplete: {new:,} of {listed_now:,} products are not in "
            "it. They may not be new, and their cost changes are not shown. Compare with an older "
            "catalog if you have one."
        )
    if missing and unreadable and not comparison.latest_incomplete:
        found.append(
            f"{_count(unreadable, 'row')} of the latest file {_has(unreadable)} no usable SKU, so "
            "some products shown as not in it may still be listed."
        )
    if report and report.shared_skus:
        found.append(
            f"{_count(len(report.shared_skus), 'SKU')} also {_belongs(len(report.shared_skus))} to "
            "another supplier, and your price file covers both. No margin is shown there. Use a "
            "price file with only this supplier's products."
        )
    if comparison.one_has_units:
        found.append(
            "Units per case were used for only one of the two files. If the cost in the other one "
            "is for a whole case, the cost changes shown here are wrong. Import that file again "
            "with its column for the units per case, and archive the old import."
        )
    if report:
        known = [p for p in report.products if p.current_profit is not None]
        below = sum(p.current_profit < 0 for p in known)
        if below >= MANY_BELOW_COST and below * 2 > len(known):
            found.append(
                f"{below:,} of {len(known):,} products seem to be sold below cost. Check that the "
                "cost is the price of one unit. If it is for a whole case, import the file again "
                "and choose the column with the units per case."
            )
    return found


def _count(number: int, what: str) -> str:
    return f"{number:,} {what}{'' if number == 1 else 's'}"


def _has(number: int) -> str:
    return "has" if number == 1 else "have"


def _belongs(number: int) -> str:
    return "belongs" if number == 1 else "belong"


def attention(p: ProductChange, m: Profitability | None) -> tuple[tuple[int, str], ...]:
    """Why a product needs the merchant's attention: (urgency, reason), most urgent first.

    Empty when nothing does. Supplier lists are often much longer than what a shop sells, so once
    there are retail prices, only the products in them count.
    """
    if m and not m.in_retail_file:
        similar = ", ".join(m.similar_priced)
        return (
            ((CHECK, f"Check: your price file has the similar SKU {similar}"),) if similar else ()
        )
    found = []
    status = m.status if m else None
    if m and m.current_profit is not None and m.current_profit < 0:
        found.append((0, "Sells below cost"))
    elif status is MarginStatus.BELOW_TARGET:
        if m.newly_below_target:
            found.append((1, "Fell below target margin"))
        else:
            found.append((2, "Below target margin"))
    if p.change is Change.MISSING and not p.in_doubt and m and m.in_retail_file:
        found.append((3, "You sell it, but it is not in the latest file"))
    rise = p.cost_change_percent
    if rise is not None and rise >= LARGE_COST_INCREASE:
        found.append((4, f"Cost up {rise.quantize(Decimal(1), ROUND_HALF_UP)}%"))
    if p.notes:
        found.append((CHECK, f"Check: {p.notes[0]}"))
    elif status is MarginStatus.NEEDS_REVIEW:
        found.append((CHECK, f"Check: {m.reasons[0]}"))
    return tuple(found)


def attention_text(p: ProductChange, m: Profitability | None) -> str:
    return "; ".join(text for _, text in attention(p, m))


def price_rise(m: Profitability | None) -> Decimal | None:
    """How much to add to a price that is below target. None when no rise is needed or known."""
    if m is None or m.status is not MarginStatus.BELOW_TARGET:
        return None
    return m.minimum_retail_price - m.retail_price


def information_changes(p: ProductChange) -> list[str]:
    return [
        f"{FIELD_LABELS[f]}: {_shown(getattr(p.old_rows[0], f))} to "
        f"{_shown(getattr(p.new_rows[0], f))}"
        for f in p.changed_fields
    ]


def notes(p: ProductChange, m: Profitability | None) -> list[str]:
    """Why a product needs attention or could not be calculated."""
    # Margin reasons repeat the comparison's notes on duplicates and costs, in more detail.
    found = [n for n in p.notes if not m or "same product" in n] + list(m.reasons if m else ())
    lines = [note[0].upper() + note[1:] + "." for note in found]
    if p.change is Change.MISSING:
        lines.append(
            "This product is not in the latest file, which may be incomplete."
            if p.in_doubt
            else "This product is not in the latest file. It may not be discontinued."
        )
    return lines


def _shown(value: object) -> str:
    return "(blank)" if value is None else f"{value}"
