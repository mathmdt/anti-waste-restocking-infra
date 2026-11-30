"""Our main number: model (quantile + newsvendor) against the fallback (same weekday, last 4 weeks),
over the same weeks, per store and category.

Simplification for levels 1-2: what is not sold on the day is thrown away (true for bread, pessimistic for
dairy; state it in DECISIONS.md or model shelf life per category).

Run:  python backtest.py --stock ../packaged_app/data/daily_stock.parquet
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaged_app" / "pipeline"))
from fallback import fallback_quantity          # noqa: E402
from newsvendor import critical_ratio, order_quantity, unit_costs  # noqa: E402


def simulate(demand: pd.DataFrame, avg_price: dict, margin: float, penalty: float, weeks: int = 8) -> pd.DataFrame:
    """demand: columns store, date, category, demand. avg_price: EUR per unit per category."""
    out = []
    demand = demand.assign(date=pd.to_datetime(demand["date"]), weekday=lambda d: d.date.dt.dayofweek)
    for (store, cat, wd), g in demand.sort_values("date").groupby(["store", "category", "weekday"]):
        cu, co = unit_costs(avg_price[cat], margin, penalty)
        ratio = critical_ratio(cu, co)
        hist = g["demand"].tolist()
        for i in range(weeks, len(hist)):
            past, actual = hist[i - weeks:i], hist[i]
            for name, q in (("model", order_quantity(past, ratio)), ("fallback", fallback_quantity(past))):
                thrown, missing = max(q - actual, 0), max(actual - q, 0)
                out.append((store, cat, g["date"].iloc[i], name, q, actual,
                            thrown * co, missing, missing * cu))
    res = pd.DataFrame(out, columns=["store", "category", "date", "policy", "ordered", "demand",
                                     "eur_thrown", "units_missing", "eur_missing"])
    return res.assign(eur_total=res.eur_thrown + res.eur_missing)   # the quantity the newsvendor minimises


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", required=True)
    args = ap.parse_args()
    demand = pd.read_parquet(args.stock)[["store", "date", "category", "demand"]]
    prices = {"bread": 1.20, "fruit_veg": 2.50, "dairy": 1.10}   # TODO: average catalogue price per category
    res = simulate(demand, prices, margin=0.40, penalty=0.50)
    summary = res.groupby(["policy", "category"])[["eur_thrown", "units_missing", "eur_missing", "eur_total"]].sum()
    print(summary)
    print(res.groupby("policy")[["eur_thrown", "units_missing", "eur_missing", "eur_total"]].sum())


if __name__ == "__main__":
    main()
