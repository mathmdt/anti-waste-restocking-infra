"""Data tests of the 18:30 DAG. A failure STOPS the forecast (stop, not warn): no `ready` order is written and
restock sends the fallback at 20:00. Each message says what is wrong in words a store manager understands.

`sales` frames have one row per store x day x category: store_id, day, category, sold, missing, demand, n_lines.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

STORES = ["S1", "S2", "S3"]
CATS = ["bread", "fruit_veg", "dairy"]


class DataTestFailed(Exception):
    """A data or sanity test failed: deterministic, never retried."""


def test_freshness(yesterday_sales: pd.DataFrame, yesterday: dt.date) -> None:
    """Yesterday's sales arrived for every store (at least one order line per store)."""
    lines = yesterday_sales.groupby("store_id")["n_lines"].sum().reindex(STORES, fill_value=0)
    late = [s for s, n in lines.items() if n == 0]
    if late:
        raise DataTestFailed(f"freshness: yesterday's sales ({yesterday}) did not arrive for store(s) "
                             f"{', '.join(late)} (0 order lines)")


def test_volume(yesterday_sales: pd.DataFrame, usual_units: pd.Series, low: float = 0.3, high: float = 3.0) -> None:
    """Units sold yesterday per store are within [0.3, 3] x the same weekday's mean over the last 4 weeks."""
    sold = yesterday_sales.groupby("store_id")["sold"].sum().reindex(STORES, fill_value=0)
    bad = [f"{s}: {sold[s]} units vs usual {usual_units[s]:.0f}" for s in STORES
           if usual_units.get(s, 0) > 0 and not low * usual_units[s] <= sold[s] <= high * usual_units[s]]
    if bad:
        raise DataTestFailed(f"volume: yesterday's sales are implausible ({'; '.join(bad)}; "
                             f"allowed {low}-{high} x usual)")


def test_values(sales: pd.DataFrame) -> None:
    """No null or negative quantity, only known stores and categories."""
    qty = sales[["sold", "missing", "demand"]]
    if qty.isna().any().any() or (qty < 0).any().any():
        raise DataTestFailed("values: null or negative quantities in the sales")
    unknown = set(sales["store_id"]) - set(STORES) | set(sales["category"]) - set(CATS)
    if unknown:
        raise DataTestFailed(f"values: unknown store or category {sorted(unknown)}")


def test_sanity(quantity: int, usual: float, label: str, factor: float = 3.0) -> None:
    """Applied to the forecast itself: a quantity above 3 x the usual is blocked."""
    if usual > 0 and quantity > factor * usual:
        raise DataTestFailed(f"sanity: {label} forecast {quantity} is more than {factor:g} x the usual "
                             f"{usual:.0f}; order blocked")
