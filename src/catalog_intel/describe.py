"""Plain wording for results, shared by the desktop interface and the exported report."""

from __future__ import annotations

from decimal import Decimal

from .compare import Change, ProductChange
from .pricing import MarginStatus, Profitability

# A supplier raising a cost by this much deserves a look even while the margin holds.
LARGE_COST_INCREASE = Decimal(10)  # percent
CHECK = 5  # the urgency of data that has to be checked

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
FIELD_LABELS = {
    "name": "Product name",
    "barcode": "Barcode",
    "brand": "Brand",
    "category": "Category",
    "description": "Description",
    "msrp": "Supplier list price (MSRP)",
}


def attention(p: ProductChange, m: Profitability | None) -> tuple[tuple[int, str], ...]:
    """Why a product needs the merchant's attention: (urgency, reason), most urgent first.

    Empty when nothing does. A product the merchant has no price for is not a problem in itself.
    """
    found = []
    status = m.status if m else None
    if m and m.current_profit is not None and m.current_profit < 0:
        found.append((0, "Sells below cost"))
    elif status is MarginStatus.BELOW_TARGET:
        if m.newly_below_target:
            found.append((1, "Fell below target margin"))
        else:
            found.append((2, "Below target margin"))
    if p.change is Change.MISSING and m and m.in_retail_file:
        found.append((3, "You sell it, but it is not in the latest file"))
    rise = p.cost_change_percent
    if rise is not None and rise >= LARGE_COST_INCREASE:
        found.append((4, f"Cost up {rise.quantize(Decimal(1))}%"))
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
        lines.append("This product is not in the latest file. It may not be discontinued.")
    return lines


def _shown(value: object) -> str:
    return "(blank)" if value is None else f"{value}"
