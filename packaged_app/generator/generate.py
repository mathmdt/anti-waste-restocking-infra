"""Seeded generator: completes the course data with what our product needs.

Reads the real orders (store, date, total, item count) and the catalogue, then writes:
  - order_lines   : which fresh products each order held (category, product, qty, price)
  - daily_stock   : evening stock per store x day x category, delivered and thrown away
Same seed -> same data. Every number comes from config.yaml, explained in ASSUMPTIONS.md.

Run:  python generate.py --config config.yaml --out ../data
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_orders(cfg: dict) -> pd.DataFrame:
    """Real orders from the course. TODO: adjust to the real file format in world/."""
    c = cfg["columns"]
    df = pd.read_csv(cfg["paths"]["orders"])
    df = df.rename(columns={c["order_id"]: "order_id", c["store"]: "store", c["date"]: "date",
                            c["total"]: "total", c["n_items"]: "n_items"})
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df[["order_id", "store", "date", "total", "n_items"]]


def load_fresh_products(cfg: dict) -> pd.DataFrame:
    """Fresh products of the catalogue, with a category among bread / fruit_veg / dairy.
    TODO: map the catalogue's own categories to ours."""
    with open(cfg["paths"]["products"], encoding="utf-8") as f:
        products = pd.DataFrame(json.load(f))
    mapping = {"bakery": "bread", "bread": "bread", "fruit": "fruit_veg", "vegetables": "fruit_veg",
               "produce": "fruit_veg", "dairy": "dairy"}
    products["category"] = products["category"].str.lower().map(mapping)
    return products.dropna(subset=["category"])[["id", "name", "category", "price"]]


def generate_order_lines(orders: pd.DataFrame, products: pd.DataFrame, cfg: dict,
                         rng: np.random.Generator) -> pd.DataFrame:
    """For each order, spend a share of its real total on fresh products, split by category.
    The lines never exceed the order's total (checked in checks.py)."""
    lo, hi = cfg["fresh_share_of_order"]
    rows = []
    for o in orders.itertuples(index=False):
        weekend = pd.Timestamp(o.date).dayofweek >= 5
        fresh_budget = o.total * rng.uniform(lo, hi)
        for cat, p in cfg["categories"].items():
            uplift = 1 + (p["weekend_uplift"] if weekend else 0.0)
            budget = fresh_budget * p["share_of_fresh_spend"] * uplift
            pool = products[products["category"] == cat]
            while budget > 0 and not pool.empty:
                prod = pool.iloc[rng.integers(len(pool))]
                if prod["price"] > budget:
                    break
                rows.append((o.order_id, o.store, o.date, cat, prod["id"], 1, float(prod["price"])))
                budget -= prod["price"]
    return pd.DataFrame(rows, columns=["order_id", "store", "date", "category", "product_id", "qty", "price"])


def generate_daily_stock(lines: pd.DataFrame, cfg: dict, rng: np.random.Generator) -> pd.DataFrame:
    """Evening stock per store x day x category: delivered = sold / (1 - waste_rate) with noise,
    thrown = delivered - sold when positive. Days with sold > delivered become stock-outs."""
    sold = lines.groupby(["store", "date", "category"], as_index=False)["qty"].sum()
    out = []
    for r in sold.itertuples(index=False):
        w = cfg["categories"][r.category]["waste_rate"]
        delivered = max(0, round(r.qty / (1 - w) * rng.normal(1.0, 0.08)))
        out.append((r.store, r.date, r.category, r.qty, delivered,
                    max(0, delivered - r.qty), max(0, r.qty - delivered)))
    return pd.DataFrame(out, columns=["store", "date", "category", "demand", "delivered", "thrown", "missing"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--out", default="../data")
    args = ap.parse_args()

    cfg = load_config(args.config)
    rng = np.random.default_rng(cfg["seed"])
    orders = load_orders(cfg)
    products = load_fresh_products(cfg)

    lines = generate_order_lines(orders, products, cfg, rng)
    stock = generate_daily_stock(lines, cfg, rng)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    lines.to_parquet(out / "order_lines.parquet", index=False)
    stock.to_parquet(out / "daily_stock.parquet", index=False)
    print(f"{len(lines)} order lines, {len(stock)} store-day-category rows written to {out}")
    # TODO: also load both tables into Postgres (the pipeline reads them there).


if __name__ == "__main__":
    main()
