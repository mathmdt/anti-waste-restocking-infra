"""The fallback order, sent at 20:00 when the forecast is not ready, and our baseline in the backtest:
the average demand of the same weekday over the last 4 weeks."""
from __future__ import annotations

import math


def fallback_quantity(same_weekday_history: list[float], weeks: int = 4) -> int:
    recent = same_weekday_history[-weeks:]
    if not recent:
        raise ValueError("no history")
    return int(math.ceil(sum(recent) / len(recent)))
