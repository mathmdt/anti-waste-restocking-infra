"""restock: holds the 20:00 deadline.

GET  /orders/{store}/{day}   tomorrow's suggested order (model if ready, else the fallback preview)
POST /corrections            the manager changes a quantity; the correction is logged
POST /publish                what the scheduler calls at 20:00: send the ready order, or the fallback

Publishing writes the order AND its outbox message in one transaction; key = store + day, so a second
publish is ignored (never sent twice). A relay moves outbox rows to the queue, notify reads the queue.
"""
from __future__ import annotations

import datetime as dt

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="restock")


class Correction(BaseModel):
    store: str
    day: dt.date
    category: str
    quantity: int
    reason: str | None = None


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/orders/{store}/{day}")
def get_order(store: str, day: dt.date):
    # TODO: SELECT from suggested_orders WHERE status='ready'; if none, compute fallback.fallback_quantity
    return {"store": store, "day": day, "source": "TODO", "lines": []}


@app.post("/corrections")
def correct(c: Correction):
    # TODO: INSERT INTO corrections (..., created_at = now()); UPDATE suggested_orders SET qty = c.quantity
    return {"logged": True, **c.model_dump()}


@app.post("/publish")
def publish(day: dt.date | None = None):
    day = day or dt.date.today() + dt.timedelta(days=1)
    # TODO, in ONE transaction per store:
    #   1. ready = SELECT ... FROM suggested_orders WHERE day = :day AND status = 'ready'
    #   2. if not ready: lines = fallback for each category; source = 'fallback'
    #   3. INSERT INTO sent_orders (store, day, ...) ON CONFLICT (store, day) DO NOTHING
    #   4. INSERT INTO outbox (key = store || day, payload, alert = source == 'fallback')
    return {"day": day, "published": "TODO"}
