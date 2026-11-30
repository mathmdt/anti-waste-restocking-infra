"""Seeded generator: completes the course data with what our product needs.

Reads the real orders (store, day, total, item count), the "missing item" tickets and the catalogue
(world/, read only), then makes:
  - order_lines : the fresh products each order held (category, product, qty, catalogue price) = what was SOLD
  - daily_stock : per store x day x category: demand, sold, delivered, evening stock, thrown, missing, expiry
Same seed -> same data (the run prints a fingerprint of both tables). Every number comes from config.yaml and is
explained in ASSUMPTIONS.md.

How the numbers are made (ASSUMPTIONS.md section 3):
  1. Each order spends a share of its REAL total on fresh products (fresh_share_of_order), split between the
     three categories (share_of_fresh_spend); bread gets +30 % on Saturday and Sunday (weekend_uplift).
     Units per category ~ Poisson(budget / mean catalogue price), products drawn from the catalogue category.
     Then units are removed until the fresh spend fits in the order's total and the fresh units fit in its
     item count: the lines can never exceed the real order.
  2. A store-day with a "missing item" ticket is a stock-out day: one category (drawn with the spend shares)
     ran out. missing = 5-15 % of what was sold, nothing thrown. Every other store-day: no stock-out.
  3. Waste: thrown ~ Poisson(waste_rate x sold), so the realised rate matches the sourced rate per category.
     Each day's delivery is one batch; what is left of it at closing is thrown at expiry (no carry-over:
     the same one-period view as the newsvendor).

Run (local):   python generate.py --config config.yaml --out ../data            -> Parquet files
Run (compose): python generate.py --config config.yaml --database-url $DATABASE_URL -> Postgres tables
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CATS = ["bread", "fruit_veg", "dairy"]
LINE_COLS = ["order_id", "line_no", "store_id", "day", "category", "product_id", "qty", "unit_price"]
STOCK_COLS = ["store_id", "day", "category", "demand", "sold", "delivered", "evening_stock", "thrown", "missing",
              "expiry_day"]


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    base = Path(path).resolve().parent
    for k, v in cfg["paths"].items():           # paths are relative to the config file
        cfg["paths"][k] = str((base / v).resolve()) if not os.path.isabs(v) else v
    if os.environ.get("WORLD_DIR"):             # in the container the world is mounted at /world
        w = os.environ["WORLD_DIR"]
        cfg["paths"]["customers"] = f"{w}/data/customers.json"
        cfg["paths"]["products"] = f"{w}/data/products.json"
    return cfg


def load_world(cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Real orders (order_id, store_id, day, total, items, weekday) and "missing item" tickets (store_id, day)."""
    with open(cfg["paths"]["customers"], encoding="utf-8") as f:
        world = json.load(f)
    oc, tc = cfg["columns"]["order"], cfg["columns"]["ticket"]
    store_key = cfg["columns"]["customer_store"]
    orders, tickets = [], []
    for c in world["customers"]:
        for o in c["orders"]:
            r = dict(zip(oc, o))
            orders.append((r["order_id"], c[store_key], r["placed_at"][:10], float(r["total_eur"]), int(r["items"])))
        for t in c["tickets"]:
            r = dict(zip(tc, t))
            if r["reason"] == cfg["missing_item_reason"]:
                tickets.append((r["ticket_id"], r["order_id"], c[store_key], r["opened_at"]))
    orders = pd.DataFrame(orders, columns=["order_id", "store_id", "day", "total", "items"])
    orders = orders.sort_values("order_id", ignore_index=True)    # fixed order -> same random draws
    orders["day"] = pd.to_datetime(orders["day"]).dt.date
    tickets = pd.DataFrame(tickets, columns=["ticket_id", "order_id", "store_id", "day"]).sort_values("ticket_id")
    tickets["day"] = pd.to_datetime(tickets["day"]).dt.date
    return orders, tickets.reset_index(drop=True)


def load_fresh_products(cfg: dict) -> pd.DataFrame:
    """Fresh products of the catalogue, with our category (bread / fruit_veg / dairy) and the catalogue price."""
    with open(cfg["paths"]["products"], encoding="utf-8") as f:
        products = pd.DataFrame(json.load(f)["products"])
    mapping = {p["catalogue_category"]: cat for cat, p in cfg["categories"].items()}
    products["our_category"] = products[cfg["columns"]["product_category"]].map(mapping)
    products = products.dropna(subset=["our_category"])
    products = products.rename(columns={cfg["columns"]["product_price"]: "price"})
    return products[["id", "name", "our_category", "price"]].sort_values("id", ignore_index=True)


def generate_order_lines(orders: pd.DataFrame, products: pd.DataFrame, cfg: dict,
                         rng: np.random.Generator) -> pd.DataFrame:
    lo, hi = cfg["fresh_share_of_order"]
    pools = {c: products[products.our_category == c] for c in CATS}
    ids = {c: pools[c]["id"].to_numpy() for c in CATS}
    prices = {c: pools[c]["price"].to_numpy() for c in CATS}
    mean_price = {c: prices[c].mean() for c in CATS}
    weekend = np.array([d.weekday() >= 5 for d in orders["day"]])
    fresh_budget = orders["total"].to_numpy() * rng.uniform(lo, hi, len(orders))

    rows = []
    for i, o in enumerate(orders.itertuples(index=False)):
        units = []                                                  # (category, product index)
        for c in CATS:
            p = cfg["categories"][c]
            uplift = 1 + (p["weekend_uplift"] if weekend[i] else 0.0)
            n = rng.poisson(fresh_budget[i] * p["share_of_fresh_spend"] * uplift / mean_price[c])
            units += [(c, j) for j in rng.integers(0, len(ids[c]), n)]
        # never more fresh units than the order's items, never more fresh euros than its total
        while units and (len(units) > o.items or sum(prices[c][j] for c, j in units) > o.total):
            units.pop(int(rng.integers(len(units))))
        counts: dict[tuple[str, int], int] = {}
        for u in units:
            counts[u] = counts.get(u, 0) + 1
        for line_no, ((c, j), q) in enumerate(sorted(counts.items()), start=1):
            rows.append((o.order_id, line_no, o.store_id, o.day, c, ids[c][j], q, round(float(prices[c][j]), 2)))
    return pd.DataFrame(rows, columns=LINE_COLS)


def generate_daily_stock(lines: pd.DataFrame, orders: pd.DataFrame, tickets: pd.DataFrame, cfg: dict,
                         rng: np.random.Generator) -> pd.DataFrame:
    days = pd.date_range(orders["day"].min(), orders["day"].max(), freq="D").date
    grid = pd.MultiIndex.from_product([cfg["stores"], days, CATS], names=["store_id", "day", "category"])
    sold = lines.groupby(["store_id", "day", "category"])["qty"].sum().reindex(grid, fill_value=0)
    stock = sold.rename("sold").reset_index()

    # stock-out days = store-days with a "missing item" ticket; one category ran out (drawn with spend shares)
    share = np.array([cfg["categories"][c]["share_of_fresh_spend"] for c in CATS])
    out_days = sorted(set(zip(tickets.store_id, tickets.day)))
    out_cat = {sd: CATS[rng.choice(3, p=share / share.sum())] for sd in out_days}
    lo, hi = cfg["stockout_missing_share"]

    missing, thrown, expiry = [], [], []
    for r in stock.itertuples(index=False):
        p = cfg["categories"][r.category]
        if out_cat.get((r.store_id, r.day)) == r.category:
            missing.append(max(1, round(r.sold * rng.uniform(lo, hi))))
            thrown.append(0)
        else:
            missing.append(0)
            thrown.append(int(rng.poisson(p["waste_rate"] * r.sold)))
        a, b = p["shelf_life_days"]
        expiry.append(r.day + timedelta(days=int(rng.integers(a, b + 1))))
    stock["missing"], stock["thrown"], stock["expiry_day"] = missing, thrown, expiry
    stock["demand"] = stock["sold"] + stock["missing"]
    stock["delivered"] = stock["sold"] + stock["thrown"]
    stock["evening_stock"] = stock["delivered"] - stock["sold"]
    return stock[STOCK_COLS]


def fingerprint(df: pd.DataFrame) -> str:
    return hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()[:16]


def load_into_postgres(url: str, lines: pd.DataFrame, stock: pd.DataFrame) -> None:
    """Replace both tables in one transaction (running the generator twice gives the same tables)."""
    import psycopg
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute("TRUNCATE order_lines, daily_stock")
        for table, df in (("order_lines", lines), ("daily_stock", stock)):
            buf = io.StringIO()
            df.to_csv(buf, index=False, header=False)
            with cur.copy(f"COPY {table} ({', '.join(df.columns)}) FROM STDIN WITH (FORMAT csv)") as cp:
                cp.write(buf.getvalue())
    print(f"loaded into Postgres: order_lines={len(lines)} rows, daily_stock={len(stock)} rows")


def generate(cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(cfg["seed"])
    orders, tickets = load_world(cfg)
    products = load_fresh_products(cfg)
    lines = generate_order_lines(orders, products, cfg, rng)
    stock = generate_daily_stock(lines, orders, tickets, cfg, rng)
    return orders, tickets, lines, stock


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--out", help="folder for Parquet files (local runs)")
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    args = ap.parse_args()

    cfg = load_config(args.config)
    orders, tickets, lines, stock = generate(cfg)
    print(f"seed={cfg['seed']} orders={len(orders)} order_lines={len(lines)} daily_stock={len(stock)}")
    print(f"fingerprint order_lines={fingerprint(lines)} daily_stock={fingerprint(stock)}")
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        lines.to_parquet(out / "order_lines.parquet", index=False)
        stock.to_parquet(out / "daily_stock.parquet", index=False)
        print(f"written to {out}")
    if args.database_url:
        load_into_postgres(args.database_url, lines, stock)


if __name__ == "__main__":
    main()
