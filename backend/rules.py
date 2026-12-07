"""Pure inventory decision rules, without I/O or mutation."""

from dataclasses import dataclass
from math import ceil, isfinite


@dataclass(frozen=True)
class Recommendation:
    reorder_point: int
    order_quantity: int
    needs_reorder: bool


def recommend_reorder(
    on_hand: int, daily_demand: float, lead_days: int, safety_stock: int,
    review_days: int = 7,
) -> Recommendation:
    """Order enough for lead time plus review period when stock is at/below the trigger."""
    if isinstance(on_hand, bool) or not isinstance(on_hand, int) or on_hand < 0:
        raise ValueError("on_hand must be a non-negative integer")
    if isinstance(daily_demand, bool) or not isinstance(daily_demand, (int, float)) or not isfinite(daily_demand) or daily_demand < 0:
        raise ValueError("daily_demand must be a finite non-negative number")
    for label, value in (("lead_days", lead_days), ("safety_stock", safety_stock), ("review_days", review_days)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{label} must be a non-negative integer")
    trigger = ceil(daily_demand * lead_days) + safety_stock
    needs_reorder = on_hand <= trigger
    target = ceil(daily_demand * (lead_days + review_days)) + safety_stock
    return Recommendation(trigger, max(0, target - on_hand) if needs_reorder else 0, needs_reorder)
