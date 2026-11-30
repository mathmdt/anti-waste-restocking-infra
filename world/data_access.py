"""Read the world's customers and show them the way Popote's LEGACY order system shows them.

The legacy service (lab 1) serves these shapes over HTTP; world/train_churn.py uses the same
functions to build its training data, so training and serving read customers the same way.

  legacy_customer(c)            -> who they are, where they live, which store serves them
  legacy_orders(c, before)      -> their orders (date, total, number of items)
  legacy_deliveries(c, before)  -> how long each delivery took (promised vs actual minutes)
  legacy_tickets(c, before)     -> their complaints to support
`before` (an ISO date, optional) keeps only what happened before that day: the past, as it
looked on that day (used to make training examples at several dates).
"""
import json
from datetime import date
from pathlib import Path

WORLD = Path(__file__).parent
DATA = WORLD / "data"


def load(name):
    return json.loads((DATA / name).read_text())


def load_customers():
    """All customers as a dict id -> record (the compact rows of customers.json), and the world's today."""
    data = load("customers.json")
    return {c["id"]: c for c in data["customers"]}, date.fromisoformat(data["today"])


def _keep(day_iso, before):
    return before is None or day_iso[:10] < before


def legacy_customer(c):
    return {"customer_id": c["id"], "first_name": c["first_name"], "last_name": c["last_name"],
            "district": c["district"], "home_node": c["home_node"], "store_id": c["store"],
            "usual_delivery_min": c["delivery_min"], "signup_date": c["signup"]}


def legacy_orders(c, before=None):
    return [{"order_id": o[0], "placed_at": o[1], "total_eur": o[2], "items": o[3]}
            for o in c["orders"] if _keep(o[1], before)]


def legacy_deliveries(c, before=None):
    return [{"order_id": o[0], "promised_min": o[4], "delivered_min": o[5]}
            for o in c["orders"] if _keep(o[1], before)]


def legacy_tickets(c, before=None):
    return [{"ticket_id": t[0], "order_id": t[1], "opened_at": t[2], "reason": t[3]}
            for t in c["tickets"] if _keep(t[2], before)]
