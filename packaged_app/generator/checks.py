"""Checks the professor asked for: is the generated data consistent with the course data?

1. Generated lines never exceed each order's real total (nor its item count).
2. The weekend effect we claim on bread (+30 % per order on Sat and Sun) is visible.
3. Days with a generated stock-out are exactly the days with "missing item" tickets.
4. (ours) The realised waste rate per category matches the sourced rate in ASSUMPTIONS.md.

Each check prints its numbers and PASS/FAIL; the script exits 1 if one fails, so a bad generation stops the
compose start. Copy the output, with the date, into docs/DECISIONS.md.

Run (local):   python checks.py --config config.yaml                 (regenerates in memory, same seed)
Run (compose): python checks.py --config config.yaml --database-url $DATABASE_URL   (reads the loaded tables)
"""
from __future__ import annotations

import argparse
import os
import sys

import pandas as pd

from generate import generate, load_config, load_fresh_products, load_world


def check_totals(lines: pd.DataFrame, orders: pd.DataFrame) -> dict:
    agg = (lines.assign(v=lines.qty * lines.unit_price.astype(float))
           .groupby("order_id").agg(fresh_eur=("v", "sum"), fresh_units=("qty", "sum")))
    m = orders.set_index("order_id").join(agg).fillna({"fresh_eur": 0, "fresh_units": 0})
    over_total = int((m.fresh_eur > m.total + 1e-6).sum())
    over_items = int((m.fresh_units > m["items"]).sum())
    return {"orders": len(m), "orders_with_fresh": int((m.fresh_units > 0).sum()),
            "orders_over_total": over_total, "orders_over_item_count": over_items,
            "fresh_share_of_spend_mean": round(float((m.fresh_eur / m.total).mean()), 3),
            "fresh_share_of_spend_max": round(float((m.fresh_eur / m.total).max()), 3),
            "PASS": over_total == 0 and over_items == 0}


def check_weekend_bread(lines: pd.DataFrame, orders: pd.DataFrame, claimed_uplift: float) -> dict:
    """Bread units per order (orders without bread count as 0), Sat+Sun vs Mon-Fri."""
    bread = lines[lines.category == "bread"].groupby("order_id")["qty"].sum()
    o = orders.set_index("order_id").join(bread.rename("bread")).fillna({"bread": 0})
    o["weekend"] = [d.weekday() >= 5 for d in o["day"]]
    wd, we = o.loc[~o.weekend, "bread"].mean(), o.loc[o.weekend, "bread"].mean()
    ratio = we / wd
    # PASS: the uplift is visible and close to what we claim (within 10 points)
    return {"bread_per_order_mon_fri": round(float(wd), 3), "bread_per_order_sat_sun": round(float(we), 3),
            "measured_uplift": f"{ratio - 1:+.1%}", "claimed_uplift": f"{claimed_uplift:+.0%}",
            "PASS": abs((ratio - 1) - claimed_uplift) <= 0.10}


def check_stockouts_vs_tickets(stock: pd.DataFrame, tickets: pd.DataFrame) -> dict:
    gen = set(map(tuple, stock.loc[stock.missing > 0, ["store_id", "day"]].drop_duplicates().values))
    real = set(map(tuple, tickets[["store_id", "day"]].drop_duplicates().values))
    both = gen & real
    return {"generated_stockout_store_days": len(gen), "missing_item_ticket_store_days": len(real),
            "in_both": len(both), "stockout_without_ticket": len(gen - real),
            "ticket_without_stockout": len(real - gen), "store_days_total": int(stock[["store_id", "day"]]
                                                                              .drop_duplicates().shape[0]),
            "PASS": gen == real}


def check_waste_rates(stock: pd.DataFrame, products: pd.DataFrame, cfg: dict) -> dict:
    """Thrown / sold in EUR per category (mean catalogue price per category), vs the sourced rate."""
    out, ok = {}, True
    for cat, p in cfg["categories"].items():
        s = stock[stock.category == cat]
        rate = s.thrown.sum() / s.sold.sum()       # same mean price on both sides: units ratio = EUR ratio
        out[f"{cat}_waste_rate"] = f"{rate:.2%} (sourced {p['waste_rate']:.1%})"
        ok &= abs(rate - p["waste_rate"]) <= 0.2 * p["waste_rate"]
    out["PASS"] = bool(ok)
    return out


def load_from_postgres(url: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    import psycopg
    def read(cur, sql):
        cur.execute(sql)
        return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        return read(cur, "SELECT * FROM order_lines"), read(cur, "SELECT * FROM daily_stock")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    args = ap.parse_args()
    cfg = load_config(args.config)

    if args.database_url:
        orders, tickets = load_world(cfg)
        lines, stock = load_from_postgres(args.database_url)
        source = "Postgres tables order_lines, daily_stock"
    else:
        orders, tickets, lines, stock = generate(cfg)
        source = f"in-memory generation, seed {cfg['seed']}"
    products = load_fresh_products(cfg)

    results = {
        "1. lines never exceed the real order": check_totals(lines, orders),
        "2. weekend effect on bread": check_weekend_bread(lines, orders, cfg["categories"]["bread"]["weekend_uplift"]),
        "3. stock-out days = 'missing item' ticket days": check_stockouts_vs_tickets(stock, tickets),
        "4. waste rate per category": check_waste_rates(stock, products, cfg),
    }
    print(f"checks on {source} (world: {len(orders)} orders, {orders.day.min()} .. {orders.day.max()})")
    for name, r in results.items():
        status = "PASS" if r.pop("PASS") else "FAIL"
        print(f"[{status}] {name}: " + ", ".join(f"{k}={v}" for k, v in r.items()))
        r["status"] = status
    failed = [n for n, r in results.items() if r["status"] == "FAIL"]
    print("ALL CHECKS PASS" if not failed else f"FAILED: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
