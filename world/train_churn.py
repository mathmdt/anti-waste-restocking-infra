"""Train Popote's churn model: will this customer order again in the next 30 days?

Run (needs the packages of world/requirements.txt, NOT needed to run the labs):
    pip install -r world/requirements.txt
    python world/train_churn.py
Writes world/churn/model.json (XGBoost), metadata.json and MODEL_CARD.md.

How the examples are made (no peeking into the future):
  pick a date D in the past (4 dates, a month apart); for every customer who had ordered before D,
  build the profile from what the legacy system knew BEFORE D (features.py), and the label is
  1 if the customer did NOT order in the 30 days from D (churn), 0 if they did.
  Customers already gone more than 120 days are left out: no model needed to call them "lost".
Train and test are split BY CUSTOMER (a customer is in one or the other), so the test AUC measures
customers the model has never seen.
"""
import json
import random
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
import xgboost as xgb

from data_access import legacy_customer, legacy_deliveries, legacy_orders, legacy_tickets, load_customers
from features import AT_RISK_ABOVE, FEATURES, build_profile, segment, to_row

SEED = 2026
OUT = Path(__file__).parent / "churn"
CUTOFFS_DAYS_AGO = [30, 60, 90, 120]
PARAMS = {"objective": "binary:logistic", "eval_metric": "auc", "max_depth": 3, "eta": 0.1,
          "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 20, "seed": SEED, "nthread": 4}
ROUNDS = 100


def roc_auc_score(labels, scores):
    """AUC = the chance that a random churner gets a higher score than a random stayer (ties count half)."""
    labels, scores = np.asarray(labels), np.asarray(scores, dtype=float)
    order = np.argsort(scores, kind="mergesort")
    ranks = np.empty(len(scores))
    sorted_scores = scores[order]
    i = 0
    while i < len(scores):   # average rank for equal scores
        j = i
        while j + 1 < len(scores) and sorted_scores[j + 1] == sorted_scores[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    pos = labels == 1
    n_pos, n_neg = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def examples(customers, today):
    rows, labels, owners = [], [], []
    for days_ago in CUTOFFS_DAYS_AGO:
        cutoff = today - timedelta(days=days_ago)
        before, window_end = cutoff.isoformat(), (cutoff + timedelta(days=30)).isoformat()
        for cid, c in customers.items():
            if c["signup"] >= before:
                continue
            orders = legacy_orders(c, before)
            if not orders:
                continue
            p = build_profile(legacy_customer(c), orders, legacy_deliveries(c, before),
                              legacy_tickets(c, before), cutoff)
            if p["recency_days"] > 120:
                continue
            ordered_again = any(before <= o[1][:10] < window_end for o in c["orders"])
            rows.append(to_row(p))
            labels.append(0 if ordered_again else 1)
            owners.append(cid)
    return np.array(rows), np.array(labels), owners


def main():
    customers, today = load_customers()
    X, y, owners = examples(customers, today)
    ids = sorted(customers)
    random.Random(SEED).shuffle(ids)
    test_ids = set(ids[: len(ids) // 4])
    test = np.array([o in test_ids for o in owners])
    dtrain = xgb.DMatrix(X[~test], y[~test], feature_names=FEATURES)
    dtest = xgb.DMatrix(X[test], y[test], feature_names=FEATURES)
    booster = xgb.train(PARAMS, dtrain, ROUNDS)
    auc_train = roc_auc_score(y[~test], booster.predict(dtrain))
    auc_test = roc_auc_score(y[test], booster.predict(dtest))
    # A baseline everyone understands: "the longer since the last order, the more at risk".
    auc_recency = roc_auc_score(y[test], X[test][:, FEATURES.index("recency_days")])

    # Speed: one customer at a time, like the churn service does it.
    booster.set_param({"nthread": 1})
    one = X[test][:1]
    for _ in range(50):
        booster.inplace_predict(one)
    start = time.perf_counter()
    for _ in range(2000):
        booster.inplace_predict(one)
    ms = (time.perf_counter() - start) / 2000 * 1000

    gain = booster.get_score(importance_type="gain")
    total_gain = sum(gain.values())
    importance = {f: round(gain.get(f, 0) / total_gain, 3) for f in FEATURES}

    OUT.mkdir(exist_ok=True)
    booster.save_model(OUT / "model.json")
    meta = {"name": "churn-xgb", "version": "1.0", "trained_on": today.isoformat(),
            "predicts": "probability that the customer does NOT order in the next 30 days",
            "features": FEATURES, "at_risk_above": AT_RISK_ABOVE,
            "examples": {"train": int((~test).sum()), "test": int(test.sum()),
                         "churn_share": round(float(y.mean()), 3)},
            "auc": {"train": round(auc_train, 3), "test": round(auc_test, 3),
                    "recency_only_baseline": round(auc_recency, 3)},
            "ms_per_prediction_1_core": round(ms, 3), "xgboost": xgb.__version__, "params": PARAMS,
            "rounds": ROUNDS, "importance_gain": importance}
    (OUT / "metadata.json").write_text(json.dumps(meta, indent=2))
    (OUT / "MODEL_CARD.md").write_text(model_card(meta, booster, customers, today))
    print(f"{len(y)} examples ({meta['examples']['churn_share']:.0%} churn), test AUC {auc_test:.3f} "
          f"(train {auc_train:.3f}, recency alone {auc_recency:.3f}), {ms:.3f} ms per prediction")


def score_now(booster, c, today):
    p = build_profile(legacy_customer(c), legacy_orders(c), legacy_deliveries(c), legacy_tickets(c), today)
    risk = float(booster.inplace_predict(np.array([to_row(p)]))[0])
    return p, risk


def model_card(meta, booster, customers, today):
    lines = [
        "# Model card: churn-xgb 1.0",
        "",
        "**What it predicts.** The probability that a Popote customer does **not** order in the next 30",
        "days (\"churn risk\"). Used by the `churn` service to put customers into segments; marketing sends",
        f"a 20% coupon to the \"at risk\" segment (risk at or above {meta['at_risk_above']}).",
        "",
        "**Data.** Synthetic: 2,000 customers of `world/data/customers.json` with a year of orders,",
        "deliveries and complaints (`make_customers.py`). Examples are made at 4 past dates (30, 60, 90 and",
        "120 days before 6 Nov 2026) from what was known before each date; label = no order in the 30 days",
        "after. Customers gone for more than 120 days are left out (a rule calls them \"lost\").",
        "",
        f"| | |\n|---|---|\n| Examples | {meta['examples']['train']} train, {meta['examples']['test']} test "
        f"(split by customer) |\n| Churn share | {meta['examples']['churn_share']:.1%} |\n"
        f"| **Test AUC** | **{meta['auc']['test']}** (train {meta['auc']['train']}) |\n"
        f"| Baseline: days since last order alone | AUC {meta['auc']['recency_only_baseline']} |\n"
        f"| Speed | {meta['ms_per_prediction_1_core']} ms per customer on one CPU core "
        f"(XGBoost {meta['xgboost']}, {meta['rounds']} trees of depth {meta['params']['max_depth']}) |\n"
        f"| File | `model.json`, {round((OUT / 'model.json').stat().st_size / 1024)} KB |",
        "",
        "**What matters most** (share of the gain):",
        "",
    ]
    for f, g in sorted(meta["importance_gain"].items(), key=lambda kv: -kv[1]):
        lines.append(f"- `{f}`: {g:.1%}")
    lines += ["", "**Two customers the labs use** (scored on 6 Nov 2026 with the full history):", ""]
    for cid in ("C-0007", "C-0042"):
        p, risk = score_now(booster, customers[cid], today)
        lines.append(f"- {cid} {p['name']}: risk {risk:.2f}, segment `{segment(p, risk)}` "
                     f"(last order {p['last_order_at']}, {p['orders_90d']} orders in 90 days, "
                     f"{p['complaints_90d']} complaint(s))")
    lines += [
        "",
        "**Limits.** Synthetic customers follow simple rules (lateness and complaints make people leave).",
        "Note how far a one-line rule goes: \"days since the last order\" alone already reaches AUC",
        f"{meta['auc']['recency_only_baseline']}; the model adds a little on top. The model does not know about prices,",
        "competitors or the weather. It ages: session 7 retrains it and asks whether to ship the new one.",
        "",
        "Rebuild (deterministic, no install on the laptop): see world/README.md.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
