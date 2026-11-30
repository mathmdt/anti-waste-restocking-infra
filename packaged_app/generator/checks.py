"""Checks the professor asked for: is the generated data consistent with the course data?

1. Generated lines never exceed each order's real total.
2. The weekend effect we claim on bread is visible.
3. Days with a generated stock-out match days with "missing item" tickets.
Print the results and copy them into docs/DECISIONS.md with the date.
"""
from __future__ import annotations

import pandas as pd


def check_totals(lines: pd.DataFrame, orders: pd.DataFrame) -> pd.Series:
    spent = (lines.assign(v=lines.qty * lines.price).groupby("order_id")["v"].sum())
    merged = orders.set_index("order_id").join(spent.rename("fresh_spent")).fillna({"fresh_spent": 0})
    over = merged[merged.fresh_spent > merged.total + 1e-6]
    return pd.Series({"orders": len(merged), "orders_over_total": len(over),
                      "fresh_share_mean": (merged.fresh_spent / merged.total).mean()})


def check_weekend_bread(lines: pd.DataFrame) -> pd.Series:
    bread = lines[lines.category == "bread"].copy()
    bread["weekend"] = pd.to_datetime(bread.date).dt.dayofweek >= 5
    per_order = bread.groupby(["order_id", "weekend"])["qty"].sum().groupby("weekend").mean()
    return pd.Series({"bread_per_order_weekday": per_order.get(False), "bread_per_order_weekend": per_order.get(True)})


def check_stockouts_vs_tickets(stock: pd.DataFrame, tickets: pd.DataFrame) -> pd.Series:
    """tickets: one row per "missing item" ticket with store and date. TODO: map real columns."""
    gen = set(map(tuple, stock.loc[stock.missing > 0, ["store", "date"]].drop_duplicates().values))
    real = set(map(tuple, tickets[["store", "date"]].drop_duplicates().values))
    both = len(gen & real)
    return pd.Series({"generated_stockout_days": len(gen), "ticket_days": len(real),
                      "overlap": both, "overlap_share_of_ticket_days": both / len(real) if real else None})


if __name__ == "__main__":
    # TODO: load orders, tickets, data/order_lines.parquet and data/daily_stock.parquet, then print the 3 checks.
    pass
