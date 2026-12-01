"""Model vs fallback on the last weeks of sales in Postgres: the dashboard's comparison.

The same rules as analysis/backtest.py (and the same newsvendor.py / fallback.py, copied from the pipeline at build
time): for each store x category x scored day, the model orders the quantile of the last 8 same weekdays at
Cu / (Cu + Co), the fallback the mean of the last 4; thrown = max(q - d, 0) at purchase price, missing =
max(d - q, 0) at margin + penalty. Scored on the last SCORED_WEEKS weeks of data, both policies on the same days.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from collections import defaultdict

import yaml

from fallback import fallback_quantity
from newsvendor import critical_ratio, order_quantity, unit_costs

CONFIG = os.environ.get("CONFIG", "/config/config.yaml")
PRODUCTS = os.environ.get("PRODUCTS", "/world/data/products.json")
CATS = ["bread", "fruit_veg", "dairy"]
HISTORY_WEEKS, SCORED_WEEKS = 8, 8


def prices_and_costs() -> dict:
    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    with open(PRODUCTS, encoding="utf-8") as f:
        products = json.load(f)["products"]
    to_ours = {p["catalogue_category"]: c for c, p in cfg["categories"].items()}
    by_cat = defaultdict(list)
    for p in products:
        if p["category"] in to_ours:
            by_cat[to_ours[p["category"]]].append(p["price_eur"])
    out = {}
    for c in CATS:
        price = round(sum(by_cat[c]) / len(by_cat[c]), 2)
        cu, co = unit_costs(price, cfg["gross_margin"], cfg["stockout_penalty_eur"])
        out[c] = {"price": price, "cu": cu, "co": co, "ratio": critical_ratio(cu, co)}
    return out


def evaluate(cur) -> dict:
    cur.execute("""
        SELECT s.store_id, s.day, s.category, COALESCE(l.sold, 0) + s.missing AS demand
        FROM daily_stock s
        LEFT JOIN (SELECT store_id, day, category, sum(qty) AS sold FROM order_lines GROUP BY 1, 2, 3) l
               USING (store_id, day, category)
        ORDER BY s.day""")
    series = defaultdict(list)                     # (store, cat, weekday) -> [(day, demand)]
    last_day = None
    for store, day, cat, demand in cur.fetchall():
        series[(store, cat, day.weekday())].append((day, int(demand)))
        last_day = day
    if last_day is None:
        return {"error": "no sales history"}
    first_scored = last_day - dt.timedelta(weeks=SCORED_WEEKS) + dt.timedelta(days=1)
    cur.execute("""SELECT count(*) FROM orders WHERE placed_at::date BETWEEN %s AND %s""", (first_scored, last_day))
    n_orders = cur.fetchone()[0]

    costs = prices_and_costs()
    tot = {p: defaultdict(float) for p in ("model", "fallback")}
    for (store, cat, _wd), pts in series.items():
        c = costs[cat]
        for i in range(HISTORY_WEEKS, len(pts)):
            day, d = pts[i]
            if day < first_scored:
                continue
            past = [x for _, x in pts[i - HISTORY_WEEKS:i]]
            for pol, q in (("model", order_quantity(past, c["ratio"])), ("fallback", fallback_quantity(past))):
                thrown, missing = max(q - d, 0), max(d - q, 0)
                t = tot[pol]
                t["eur_thrown"] += thrown * c["co"]
                t["eur_missing"] += missing * c["cu"]
                t["units_missing"] += missing
                t["days"] += 1
                t["stockout_days"] += missing > 0
    store_weeks = 3 * SCORED_WEEKS
    res = {}
    for pol, t in tot.items():
        res[pol] = {"eur_thrown_per_store_week": round(t["eur_thrown"] / store_weeks, 1),
                    "missing_per_100_orders": round(100 * t["units_missing"] / n_orders, 1) if n_orders else None,
                    "eur_total_cost_per_store_week": round((t["eur_thrown"] + t["eur_missing"]) / store_weeks, 1),
                    "stockout_share_pct": round(100 * t["stockout_days"] / t["days"], 1) if t["days"] else None}
    return {"from": first_scored.isoformat(), "to": last_day.isoformat(), "weeks": SCORED_WEEKS,
            "orders": n_orders, **res,
            "critical_ratio": {c: round(costs[c]["ratio"], 3) for c in CATS}}
