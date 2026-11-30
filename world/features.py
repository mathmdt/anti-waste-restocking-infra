"""From what the legacy order system says about a customer to a PROFILE, then to model features.

Used by world/train_churn.py (training) and by the `churn` service (serving): the same code on both
sides, so the model sees in production exactly what it saw in training.

  build_profile(customer, orders, deliveries, tickets, today) -> profile (a small JSON-able dict)
  to_row(profile)        -> the list of numbers the churn model reads, in FEATURES order
  segment(profile, risk) -> "new", "loyal", "regular", "at_risk" or "lost"
  ACTIONS[segment]       -> what marketing does with that segment
"""
from datetime import date

FEATURES = [
    "recency_days",          # days since the last order
    "orders_30d",            # orders in the last 30 days
    "orders_90d",
    "orders_365d",
    "avg_basket_eur",        # average order value over the last year
    "tenure_days",           # days since signup
    "late_share_90d",        # share of the last 90 days' deliveries more than 10 minutes late
    "avg_delay_last5_min",   # average lateness of the last 5 deliveries (0 when on time)
    "complaints_90d",        # support tickets in the last 90 days
    "days_since_complaint",  # 999 when never
    "delivery_minutes",      # usual ride time from the store (far = more likely late)
]
NEVER = 999
AT_RISK_ABOVE = 0.6

ACTIONS = {"new": "welcome offer", "loyal": "none", "regular": "none",
           "at_risk": "send a 20% coupon", "lost": "win-back email"}


def _days(today, iso):
    return (today - date.fromisoformat(iso[:10])).days


def build_profile(customer, orders, deliveries, tickets, today):
    """customer, orders, deliveries, tickets: the JSON the legacy system returns. today: a date."""
    ages = [_days(today, o["placed_at"]) for o in orders]
    last_year = [o for o, a in zip(orders, ages) if a < 365]
    late_by = {d["order_id"]: max(0, d["delivered_min"] - d["promised_min"]) for d in deliveries}
    recent = [o["order_id"] for o, a in zip(orders, ages) if a < 90]
    last5 = [o["order_id"] for o in sorted(orders, key=lambda o: o["placed_at"])[-5:]]
    complaint_ages = [_days(today, t["opened_at"]) for t in tickets]
    return {
        "customer_id": customer["customer_id"],
        "name": f"{customer['first_name']} {customer['last_name']}",
        "first_name": customer["first_name"],
        "district": customer["district"],
        "store_id": customer["store_id"],
        "last_order_at": max((o["placed_at"] for o in orders), default=None),
        "recency_days": min(ages, default=NEVER),
        "orders_30d": sum(a < 30 for a in ages),
        "orders_90d": sum(a < 90 for a in ages),
        "orders_365d": len(last_year),
        "avg_basket_eur": round(sum(o["total_eur"] for o in last_year) / len(last_year), 2) if last_year else 0.0,
        "tenure_days": _days(today, customer["signup_date"]),
        "late_share_90d": round(sum(late_by.get(i, 0) > 10 for i in recent) / len(recent), 3) if recent else 0.0,
        "avg_delay_last5_min": round(sum(late_by.get(i, 0) for i in last5) / len(last5), 1) if last5 else 0.0,
        "complaints_90d": sum(a < 90 for a in complaint_ages),
        "days_since_complaint": min(complaint_ages, default=NEVER),
        "delivery_minutes": customer["usual_delivery_min"],
    }


def to_row(profile):
    return [float(profile[f]) for f in FEATURES]


def segment(profile, risk):
    if profile["orders_365d"] == 0 or profile["recency_days"] > 90:
        return "lost"
    if profile["tenure_days"] < 30:
        return "new"
    if risk >= AT_RISK_ABOVE:
        return "at_risk"
    if profile["orders_90d"] >= 6 and risk < 0.3:
        return "loyal"
    return "regular"
