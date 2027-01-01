"""Gross margin analysis of a catalog comparison against the merchant's retail prices.

Previous and current margins both use the retail price supplied for the analysis, so a difference
between them comes only from the wholesale cost. The previous margin is therefore not necessarily
what the merchant earned at the time.

Gross profit here is retail price minus wholesale cost. Shipping, transaction fees, taxes, overhead
and other expenses are not included.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext
from enum import StrEnum

from .compare import Comparison, ProductChange, amount_text
from .model import CatalogError, RetailPrice, RetailPriceList
from .normalize import loose_key

# Currencies whose smallest unit is not 0.01 (ISO 4217).
WHOLE_UNIT_CURRENCIES = frozenset(
    "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF".split()
)
THREE_DECIMAL_CURRENCIES = frozenset("BHD IQD JOD KWD LYD OMR TND".split())


class MarginStatus(StrEnum):
    ON_TARGET = "on_target"  # at or above the target
    BELOW_TARGET = "below_target"
    UNKNOWN = "unknown"  # a cost or retail price is missing or unusable
    NEEDS_REVIEW = "needs_review"  # the data is ambiguous or implausible
    NOT_IN_LATEST = "not_in_latest"  # no current cost, because the product is not listed


class Trend(StrEnum):
    IMPROVED = "improved"
    DETERIORATED = "deteriorated"
    UNCHANGED = "unchanged"
    UNKNOWN = "unknown"  # there is no usable previous or current figure


@dataclass(frozen=True)
class Profitability:
    """Figures are exact and None when they cannot be known. Margins are fractions of 1."""

    product: ProductChange  # carries the comparison status, which is separate from `status`
    status: MarginStatus
    trend: Trend
    newly_below_target: bool = False
    in_retail_file: bool = False  # even if its price there cannot be used
    similar_priced: tuple[str, ...] = ()  # SKUs in that file that are written almost the same
    retail_price: Decimal | None = None
    previous_profit: Decimal | None = None
    current_profit: Decimal | None = None
    previous_margin: Decimal | None = None
    current_margin: Decimal | None = None
    minimum_retail_price: Decimal | None = None  # needs only the current cost
    reasons: tuple[str, ...] = ()  # why something could not be calculated

    @property
    def margin_deterioration_points(self) -> Decimal | None:
        """Percentage points of margin lost. Negative when the margin improved."""
        if self.previous_margin is None or self.current_margin is None:
            return None
        return (self.previous_margin - self.current_margin) * 100


@dataclass(frozen=True)
class OtherCatalog:
    """The latest catalog of another supplier, to notice SKUs that both of them use."""

    supplier_name: str
    skus: frozenset[str]
    same_price_file: bool  # its retail prices come from the same file


@dataclass(frozen=True)
class ProfitabilityReport:
    comparison: Comparison
    retail: RetailPriceList
    target_margin: Decimal
    products: tuple[Profitability, ...]
    unmatched_retail_skus: tuple[str, ...]  # priced by the merchant, but in neither catalog
    shared_skus: tuple[str, ...] = ()  # priced, but the price may be for another supplier's product

    def groups(self) -> dict[str, list[Profitability]]:
        """Products by what needs attention. One product can be in several groups."""
        items = self.products
        cannot = (MarginStatus.UNKNOWN, MarginStatus.NEEDS_REVIEW)
        return {
            "newly_below_target": [p for p in items if p.newly_below_target],
            "below_target": [p for p in items if p.status is MarginStatus.BELOW_TARGET],
            "negative_profit": [p for p in items if p.current_profit and p.current_profit < 0],
            "deteriorated": [p for p in items if p.trend is Trend.DETERIORATED],
            "improved": [p for p in items if p.trend is Trend.IMPROVED],
            "cannot_evaluate": [p for p in items if p.status in cannot],
            "not_in_latest": [p for p in items if p.status is MarginStatus.NOT_IN_LATEST],
        }

    def to_dict(self) -> dict:
        """JSON-ready form. Percentages are rounded; statuses come from the exact figures."""
        return {
            "comparison": self.comparison.to_dict(),
            "profitability": {
                "basis": "Gross profit is retail price minus wholesale cost. Shipping, fees, "
                "taxes and overhead are excluded. Previous and current margins both use the "
                "supplied retail price.",
                "currency": self.retail.currency,
                "target_margin_percent": _percent(self.target_margin),
                "retail_source_name": self.retail.source_name,
                "retail_source_sha256": self.retail.source_sha256,
                "groups": {k: [p.product.sku for p in v] for k, v in self.groups().items()},
                "products": [_product_dict(p) for p in self.products],
                "unmatched_retail_skus": list(self.unmatched_retail_skus),
                "shared_skus": list(self.shared_skus),
                "retail_vendor": self.retail.vendor,
                "retail_issues": [
                    {
                        "code": i.code.value,
                        "severity": i.severity.value,
                        "row": i.row_number,
                        "message": i.message,
                    }
                    for i in self.retail.issues
                ],
            },
        }


def parse_target_margin(text: str) -> Decimal:
    """Turn a percentage such as '40' or '37.5%' into a fraction."""
    try:
        percent = Decimal(text.strip().removesuffix("%"))
    except ArithmeticError as exc:
        raise CatalogError(f"'{text}' is not a percentage. Use a number such as 40.") from exc
    if not percent.is_finite():
        raise CatalogError(f"'{text}' is not a percentage. Use a number such as 40.")
    if 0 < percent < 1:
        raise CatalogError(f"The target margin is a percentage: use 40 for 40%, not {text}.")
    return _check_target(percent / 100)


def currency_unit(currency: str) -> Decimal:
    """Smallest amount the currency can express."""
    if currency in WHOLE_UNIT_CURRENCIES:
        return Decimal(1)
    if currency in THREE_DECIMAL_CURRENCIES:
        return Decimal("0.001")
    return Decimal("0.01")


def minimum_retail_price(cost: Decimal, target_margin: Decimal, currency: str) -> Decimal:
    """Lowest price that reaches the target, rounded up so that rounding never misses it."""
    with localcontext(prec=50):
        price = cost / (1 - _check_target(target_margin))
        return price.quantize(currency_unit(currency), ROUND_CEILING)


def analyze(
    comparison: Comparison,
    retail: RetailPriceList,
    target_margin: Decimal,
    others: Sequence[OtherCatalog] = (),
) -> ProfitabilityReport:
    _check_target(target_margin)
    if retail.supplier.id != comparison.new.supplier.id:
        raise CatalogError("The retail prices belong to a different supplier than the catalogs.")
    if retail.currency != comparison.new.currency:
        raise CatalogError(
            f"The retail prices are in {retail.currency} but the catalogs are in "
            f"{comparison.new.currency}, so margins cannot be calculated."
        )
    prices: dict[str, list[RetailPrice]] = defaultdict(list)
    for price in retail.prices:
        if price.sku is not None:
            prices[price.sku].append(price)
    own = {c.sku for c in comparison.changes}
    unmatched = sorted(prices.keys() - own)
    shared = _shared_skus(own, prices.keys(), retail, others)
    similar = defaultdict(list)
    for sku in unmatched:
        similar[loose_key(sku)].append(sku)

    with localcontext(prec=50):
        products = tuple(
            _evaluate(
                change,
                prices.get(change.sku, []),
                similar[loose_key(change.sku)],
                target_margin,
                retail.currency,
                shared.get(change.sku),
            )
            for change in comparison.changes
        )
    return ProfitabilityReport(
        comparison, retail, target_margin, products, tuple(unmatched), tuple(sorted(shared))
    )


def _shared_skus(own, priced, retail: RetailPriceList, others) -> dict[str, str]:
    """Priced SKUs that another supplier uses too, when the price file covers both suppliers.

    The file covers another supplier if that supplier uses it as well, or if it has SKUs that only
    that supplier has. A file limited to one vendor cannot be mistaken this way.
    """
    if retail.vendor:
        return {}
    found = {}
    for other in others:
        if other.same_price_file or (other.skus - own) & priced:
            found |= dict.fromkeys(own & other.skus & priced, other.supplier_name)
    return found


def _evaluate(
    change: ProductChange,
    price_rows: list[RetailPrice],
    similar: list[str],
    target: Decimal,
    currency: str,
    shared_with: str | None,
) -> Profitability:
    review: list[str] = []
    unknown: list[str] = []
    retail = _retail_price(price_rows, similar, review, unknown)
    if shared_with and retail is not None:
        review.append(
            f"{shared_with} has a product with this SKU too, and your price file covers both "
            "suppliers, so the price may not be for this product"
        )
        retail = None
    current = _cost(change.new_rows, "latest", review, unknown) if change.new_rows else None
    # A bad previous cost only hides the trend. The current margin is still sound.
    history: list[str] = []
    previous = _cost(change.old_rows, "previous", history, history) if change.old_rows else None

    old_profit = old_margin = new_profit = new_margin = None
    if retail is not None and previous is not None:
        old_profit = retail - previous
        old_margin = old_profit / retail
    if retail is not None and current is not None:
        new_profit = retail - current
        new_margin = new_profit / retail

    trend = Trend.UNKNOWN
    if old_profit is not None and new_profit is not None:
        if new_profit < old_profit:
            trend = Trend.DETERIORATED
        elif new_profit > old_profit:
            trend = Trend.IMPROVED
        else:
            trend = Trend.UNCHANGED

    newly_below = False
    if not change.new_rows:
        status = MarginStatus.NOT_IN_LATEST
    elif review:
        status = MarginStatus.NEEDS_REVIEW
    elif new_profit is None:
        status = MarginStatus.UNKNOWN
    # Multiplying avoids the rounding of a division, so exact boundaries are judged correctly.
    elif new_profit < target * retail:
        status = MarginStatus.BELOW_TARGET
        newly_below = old_profit is not None and old_profit >= target * retail
    else:
        status = MarginStatus.ON_TARGET

    return Profitability(
        product=change,
        status=status,
        trend=trend,
        newly_below_target=newly_below,
        in_retail_file=bool(price_rows),
        similar_priced=() if price_rows else tuple(similar),
        retail_price=retail,
        previous_profit=old_profit,
        current_profit=new_profit,
        previous_margin=old_margin,
        current_margin=new_margin,
        minimum_retail_price=(
            None if current is None else minimum_retail_price(current, target, currency)
        ),
        reasons=(*review, *unknown, *history),
    )


def _cost(rows, label: str, review: list[str], unknown: list[str]) -> Decimal | None:
    if len(rows) > 1:
        review.append(f"the SKU appears {len(rows)} times in the {label} catalog")
        return None
    cost = rows[0].cost
    if cost is None:
        unknown.append(f"the {label} catalog has no usable cost")
    elif cost == 0:
        # Usually a placeholder. Treating it as real would report a 100% margin.
        review.append(f"the cost in the {label} catalog is zero")
        return None
    return cost


def _retail_price(
    rows: list[RetailPrice], similar: list[str], review: list[str], unknown: list[str]
) -> Decimal | None:
    if len(rows) > 1:
        review.append(f"the SKU appears {len(rows)} times in the retail prices")
        return None
    if not rows:
        hint = f" (similar SKU found: {', '.join(similar)})" if similar else ""
        unknown.append(f"there is no retail price for this SKU{hint}")
        return None
    price = rows[0].price
    if price is None:
        unknown.append("the retail price is not usable")
    elif price == 0:
        unknown.append("the retail price is zero")
        return None
    return price


def _check_target(target_margin: Decimal) -> Decimal:
    if not 0 <= target_margin < 1:
        raise CatalogError("The target margin must be at least 0% and below 100%.")
    return target_margin


def round_points(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), ROUND_HALF_UP)


def _percent(fraction: Decimal | None) -> str | None:
    return None if fraction is None else amount_text(round_points(fraction * 100))


def _product_dict(p: Profitability) -> dict:
    points = p.margin_deterioration_points
    return {
        "sku": p.product.sku,
        "comparison_status": p.product.change.value,
        "margin_status": p.status.value,
        "trend": p.trend.value,
        "newly_below_target": p.newly_below_target,
        "previous_cost": amount_text(p.product.old_cost),
        "current_cost": amount_text(p.product.new_cost),
        "cost_difference": amount_text(p.product.cost_difference),
        "cost_change_percent": amount_text(p.product.cost_change_percent),
        "retail_price": amount_text(p.retail_price),
        "previous_gross_profit": amount_text(p.previous_profit),
        "current_gross_profit": amount_text(p.current_profit),
        "previous_gross_margin_percent": _percent(p.previous_margin),
        "current_gross_margin_percent": _percent(p.current_margin),
        "margin_deterioration_points": None
        if points is None
        else amount_text(round_points(points)),
        "minimum_retail_price_for_target": amount_text(p.minimum_retail_price),
        "reasons": list(p.reasons),
    }
