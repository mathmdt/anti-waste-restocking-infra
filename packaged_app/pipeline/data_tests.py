"""Data tests of the 18:30 DAG. A failure STOPS the forecast (stop, not warn): the fallback is sent at 20:00."""
from __future__ import annotations

import datetime as dt

import pandas as pd


class DataTestFailed(Exception):
    pass


def test_freshness(sales: pd.DataFrame, today: dt.date) -> None:
    if sales.empty or pd.to_datetime(sales["date"]).dt.date.max() < today:
        raise DataTestFailed(f"no sales for {today}: yesterday's or today's data did not arrive")


def test_volume(sales_today: pd.DataFrame, usual_daily_rows: float, min_share: float = 0.3) -> None:
    if len(sales_today) < min_share * usual_daily_rows:
        raise DataTestFailed(f"only {len(sales_today)} rows today, usual is about {usual_daily_rows:.0f}")


def test_values(sales: pd.DataFrame) -> None:
    if sales["qty"].isna().any() or (sales["qty"] < 0).any():
        raise DataTestFailed("null or negative quantities")


def test_sanity(quantity: int, usual: float, factor: float = 3.0) -> None:
    """Applied to the forecast itself: a quantity above 3 x the usual is blocked."""
    if usual > 0 and quantity > factor * usual:
        raise DataTestFailed(f"forecast {quantity} is more than {factor} x the usual {usual:.0f}")
