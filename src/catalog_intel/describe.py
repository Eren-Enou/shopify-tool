"""Plain wording for results, shared by the desktop interface and the exported report."""

from __future__ import annotations

from .compare import Change, ProductChange
from .pricing import MarginStatus, Profitability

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
