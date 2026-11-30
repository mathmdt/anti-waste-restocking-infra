"""Our main number: the model (quantile of the last 8 same weekdays + newsvendor) against the fallback
(average of the same weekday over the last 4 weeks), on the SAME days, per store and category.

Data: the seeded generator's daily_stock (demand = sold + missing), regenerated in memory with seed 42, so the
backtest needs no Docker and no database. Prices: the mean catalogue price per category (world/data/products.json).

Rules of the simulation (levels 1-2, same as the generator's "one batch per day"):
  - each evening a policy orders q units for tomorrow; tomorrow's demand d is the generated demand
  - thrown = max(q - d, 0), valued at the purchase price (Co); missing = max(d - q, 0), costed at Cu
  - the first 8 weeks only feed the history; both policies are scored on the same 44 weeks

Outputs (one command, reproducible):
  docs/backtest.md   the tables (main result, per category, per store, penalty sensitivity)
  docs/backtest.png  the chart (model vs fallback)

Run:  pip install -r analysis/requirements.txt && python analysis/backtest.py
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaged_app" / "pipeline"))
sys.path.insert(0, str(ROOT / "packaged_app" / "generator"))
from fallback import fallback_quantity                              # noqa: E402
from generate import generate, load_config, load_fresh_products     # noqa: E402
from newsvendor import critical_ratio, order_quantity, unit_costs   # noqa: E402

CATS = ["bread", "fruit_veg", "dairy"]
HISTORY_WEEKS = 8                       # the model reads the last 8 same weekdays; the fallback the last 4


def simulate(stock: pd.DataFrame, price: dict, margin: float, penalty: float) -> pd.DataFrame:
    """One row per policy x store x category x scored day."""
    rows = []
    stock = stock.assign(day=pd.to_datetime(stock["day"]), weekday=lambda d: d.day.dt.dayofweek)
    for (store, cat, _wd), g in stock.sort_values("day").groupby(["store_id", "category", "weekday"]):
        cu, co = unit_costs(price[cat], margin, penalty)
        ratio = critical_ratio(cu, co)
        hist, days = g["demand"].tolist(), g["day"].tolist()
        for i in range(HISTORY_WEEKS, len(hist)):
            past, d = hist[i - HISTORY_WEEKS:i], hist[i]
            for policy, q in (("model", order_quantity(past, ratio)), ("fallback", fallback_quantity(past))):
                thrown, missing = max(q - d, 0), max(d - q, 0)
                rows.append((policy, store, cat, days[i], q, d, thrown, missing, thrown * co, missing * cu,
                             min(q, d) * price[cat]))
    return pd.DataFrame(rows, columns=["policy", "store_id", "category", "day", "ordered", "demand",
                                       "units_thrown", "units_missing", "eur_thrown", "eur_missing", "eur_sold"])


def summarise(res: pd.DataFrame, orders_per_day: pd.Series, by: list[str], tickets_per_missing: float) -> pd.DataFrame:
    """€ thrown per store-week, missing units and estimated tickets per 100 orders, total cost per store-week."""
    days = res["day"].drop_duplicates()
    n_orders = orders_per_day[orders_per_day.index.get_level_values("day").isin(days.dt.date)]
    n_weeks = days.nunique() / 7
    g = res.groupby(["policy"] + by)
    out = g[["eur_thrown", "eur_missing", "units_missing", "eur_sold"]].sum()
    out["store_weeks"] = g["store_id"].nunique() * n_weeks
    if "store_id" in by:
        orders = n_orders.groupby("store_id").sum().reindex(out.index.get_level_values("store_id")).to_numpy()
    else:
        orders = n_orders.sum()
    t = pd.DataFrame(index=out.index)
    t["eur_thrown_per_store_week"] = out.eur_thrown / out.store_weeks
    t["waste_pct_of_sales"] = 100 * out.eur_thrown / out.eur_sold
    t["missing_units_per_100_orders"] = 100 * out.units_missing / orders
    t["est_tickets_per_100_orders"] = t.missing_units_per_100_orders * tickets_per_missing
    t["eur_total_cost_per_store_week"] = (out.eur_thrown + out.eur_missing) / out.store_weeks
    t["stockout_share_of_days"] = 100 * g.apply(lambda x: (x.units_missing > 0).mean(), include_groups=False)
    return t.round(2)


def change(t: pd.DataFrame, col: str) -> str:
    f, m = t.loc["fallback", col], t.loc["model", col]
    return f"{(m - f) / f:+.0%}" if f else "n/a"


def chart(by_cat: pd.DataFrame, path: Path, penalty: float) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    colors = {"model": "#2a78d6", "fallback": "#eb6834"}          # categorical slots 1 and 2
    ink, muted, surface = "#0b0b0b", "#52514e", "#fcfcfb"
    panels = [("eur_thrown_per_store_week", "€ thrown away\nper store per week"),
              ("missing_units_per_100_orders", "Units missing\nper 100 orders"),
              ("eur_total_cost_per_store_week", "Total cost (thrown + missing)\n€ per store per week")]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.4), facecolor=surface)
    x, w = np.arange(len(CATS)), 0.36
    for ax, (col, title) in zip(axes, panels):
        ax.set_facecolor(surface)
        for k, pol in enumerate(["fallback", "model"]):
            vals = [by_cat.loc[(pol, c), col] for c in CATS]
            bars = ax.bar(x + (k - 0.5) * (w + 0.02), vals, w, color=colors[pol], label=pol, zorder=2)
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, b.get_height(), f"{v:.1f}", ha="center", va="bottom",
                        fontsize=8.5, color=ink)
        ax.set_title(title, loc="left", fontsize=10.5, color=ink)
        ax.set_xticks(x, ["Bread", "Fruit & veg", "Dairy"], color=ink)
        ax.tick_params(axis="y", colors=muted, labelsize=8.5)
        ax.grid(axis="y", color="#e4e3df", linewidth=0.8, zorder=0)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color(muted)
    handles = [plt.Rectangle((0, 0), 1, 1, color=colors[p]) for p in ("model", "fallback")]
    fig.legend(handles, ["Model: 8-week quantile + newsvendor", "Fallback: same weekday, last 4 weeks"],
               loc="upper right", ncol=2, frameon=False, fontsize=9.5)
    fig.suptitle(f"Model vs fallback, same 44 weeks, 3 stores (stock-out penalty {penalty:.2f} €)",
                 x=0.01, ha="left", fontsize=12, color=ink)
    fig.text(0.01, 0.01, "Source: analysis/backtest.py on the seeded generator (seed 42). "
             "Thrown valued at purchase price; missing costed at margin + penalty.", fontsize=8, color=muted)
    fig.tight_layout(rect=(0, 0.04, 1, 0.9))
    fig.savefig(path, dpi=150, facecolor=surface)


def md_table(df: pd.DataFrame) -> str:
    df = df.reset_index()
    head = "| " + " | ".join(df.columns) + " |\n| " + " | ".join("---" for _ in df.columns) + " |\n"
    return head + "".join("| " + " | ".join(str(v) for v in r) + " |\n" for r in df.itertuples(index=False))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "packaged_app" / "generator" / "config.yaml"))
    ap.add_argument("--out", default=str(ROOT / "docs"))
    args = ap.parse_args()

    cfg = load_config(args.config)
    margin, penalty = cfg["gross_margin"], cfg["stockout_penalty_eur"]
    orders, tickets, lines, stock = generate(cfg)
    products = load_fresh_products(cfg)
    price = products.groupby("our_category")["price"].mean().round(2).to_dict()
    orders_per_day = orders.groupby(["store_id", "day"]).size()
    # calibration for the guardrail: in the generated history, real "missing item" tickets per missing unit
    tickets_per_missing = len(tickets) / stock["missing"].sum()

    res = simulate(stock, price, margin, penalty)
    total = summarise(res, orders_per_day, [], tickets_per_missing)
    by_cat = summarise(res, orders_per_day, ["category"], tickets_per_missing)
    by_store = summarise(res, orders_per_day, ["store_id"], tickets_per_missing)

    sens = []
    for p in (0.0, 0.25, 0.50, 1.00, 2.00):
        t = summarise(simulate(stock, price, margin, p), orders_per_day, [], tickets_per_missing)
        ratios = {c: critical_ratio(*unit_costs(price[c], margin, p)) for c in CATS}
        sens.append({"penalty_eur": p, "critical_ratio_bread/fv/dairy": "/".join(f"{ratios[c]:.2f}" for c in CATS),
                     "model_eur_thrown_psw": t.loc["model", "eur_thrown_per_store_week"],
                     "change_thrown_vs_fallback": change(t, "eur_thrown_per_store_week"),
                     "model_missing_per_100": t.loc["model", "missing_units_per_100_orders"],
                     "change_missing_vs_fallback": change(t, "missing_units_per_100_orders"),
                     "change_total_cost_vs_fallback": change(t, "eur_total_cost_per_store_week")})
    sens = pd.DataFrame(sens).set_index("penalty_eur")

    out = Path(args.out)
    chart(by_cat, out / "backtest.png", penalty)
    days = res["day"]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    hist_rate = {c: 100 * stock[stock.category == c].thrown.sum() / stock[stock.category == c].sold.sum() for c in CATS}
    md = [f"# Backtest: model vs fallback\n",
          f"Generated by `python analysis/backtest.py` on {stamp}. Seed {cfg['seed']}; scored days "
          f"{days.min().date()} .. {days.max().date()} ({days.nunique()} days, both policies on the same days); "
          f"3 stores x 3 categories. Prices = mean catalogue price per category: "
          + ", ".join(f"{c} {price[c]:.2f} €" for c in CATS)
          + f". Margin {margin:.0%}, stock-out penalty {penalty:.2f} €.\n",
          "Thrown is valued at the purchase price (Co); missing at the lost margin + penalty (Cu). "
          f"Estimated tickets = missing units x {tickets_per_missing:.3f} (real 'missing item' tickets per missing "
          "unit in the generated history).\n",
          "## Main result (all stores, all categories)\n", md_table(total),
          "\nChange model vs fallback: € thrown " + change(total, "eur_thrown_per_store_week")
          + ", missing units per 100 orders " + change(total, "missing_units_per_100_orders")
          + ", total cost " + change(total, "eur_total_cost_per_store_week") + ".\n",
          "## Per category\n", md_table(by_cat), "\n## Per store\n", md_table(by_store),
          "\n## Sensitivity to the stock-out penalty (model; the fallback does not depend on it)\n", md_table(sens),
          "\n## For reference: the generated history\n",
          "The history is built to match the sourced waste rates and the ticket days (it is not a policy that could "
          "be run): waste " + ", ".join(f"{c} {hist_rate[c]:.2f} %" for c in CATS) + " of sales.\n",
          "\n![model vs fallback](backtest.png)\n"]
    (out / "backtest.md").write_text("\n".join(md), encoding="utf-8")
    pd.set_option("display.width", 200)
    print(total, "\n", by_cat, "\n", by_store, "\n", sens)
    print(f"written {out / 'backtest.md'} and {out / 'backtest.png'}")


if __name__ == "__main__":
    main()
