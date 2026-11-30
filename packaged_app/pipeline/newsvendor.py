"""Newsvendor: how much to order of a perishable product before knowing demand.

Order the demand quantile at the critical ratio Cu / (Cu + Co):
  Cu = cost of one unit missing   (lost margin + penalty for an unhappy customer)
  Co = cost of one unit too many  (the purchase price, thrown away)
"""
from __future__ import annotations

import math


def unit_costs(selling_price: float, gross_margin: float, stockout_penalty: float) -> tuple[float, float]:
    purchase = selling_price * (1 - gross_margin)
    cu = selling_price - purchase + stockout_penalty
    co = purchase
    return cu, co


def critical_ratio(cu: float, co: float) -> float:
    if cu <= 0 or co <= 0:
        raise ValueError("costs must be positive")
    return cu / (cu + co)


def order_quantity(history: list[float], ratio: float) -> int:
    """Empirical quantile of past demand (e.g. the last 8 same weekdays) at the critical ratio."""
    if not history:
        raise ValueError("no history")
    xs = sorted(history)
    pos = ratio * (len(xs) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    q = xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)
    return int(math.ceil(q))


if __name__ == "__main__":
    cu, co = unit_costs(1.20, 0.40, 0.50)              # a 1.20 EUR baguette, see ASSUMPTIONS.md
    r = critical_ratio(cu, co)
    print(f"baguette: Cu={cu:.2f} Co={co:.2f} ratio={r:.2f}")
    print("order:", order_quantity([38, 42, 35, 50, 41, 39, 44, 47], r))
