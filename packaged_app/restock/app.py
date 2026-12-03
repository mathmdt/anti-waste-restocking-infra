"""restock: holds the 20:00 deadline.

GET  /                        the store manager's screen (tomorrow's orders, corrections, messages)
GET  /orders/{store}/{day}    tomorrow's order: the model's if the pipeline made it 'ready', else the fallback
GET  /orders/{store}/{day}/why  read only: the numbers behind each line (last 8 same weekdays, costs), for the screen
POST /corrections             the manager changes a quantity before 20:00; every correction is kept
POST /publish                 what the scheduler calls at 20:00 (and the demo, by hand): send the ready order,
                              or the fallback, for each store
GET  /health, /metrics        for the hub (same contract as the course's services)

Publishing writes the order AND its outbox message in ONE transaction, with the key store + day: a second publish
finds the order and sends nothing (never twice). A relay (a thread of this service) moves outbox rows to the queue
(Redis list q:orders) and marks them sent; if the queue is down, the rows wait in the outbox (never lost).
notify reads the queue: supplier + manager, with an alert when the fallback was sent.

The fallback (average of the same weekday over the last 4 weeks) is computed from Postgres alone: it still works
when the pipeline, the lake or the forecast are down.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import threading
import time
from pathlib import Path

import httpx
import psycopg
import redis
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from metrics import log, metrics

DB = os.environ.get("DATABASE_URL", "postgresql://popote:popote-local-only@localhost:5432/popote")
QUEUE_URL = os.environ.get("QUEUE_URL", "redis://queue:6379/0")
NOTIFY_URL = os.environ.get("NOTIFY_URL", "http://notify:8003")
BUSINESS_DAY = dt.date.fromisoformat(os.environ.get("BUSINESS_DAY", "2026-11-06"))
PUBLISH_AT = os.environ.get("PUBLISH_AT", "20:00")
STORES = ["S1", "S2", "S3"]
CATS = ["bread", "fruit_veg", "dairy"]
QUEUE = "q:orders"

state = {"relayed": 0, "relay_ok": True, "relay_detail": "not started", "last_deadline": None}


def tomorrow() -> dt.date:
    return BUSINESS_DAY + dt.timedelta(days=1)


def check(store: str, category: str | None = None) -> None:
    if store not in STORES:
        raise HTTPException(404, f"unknown store {store} (S1, S2, S3)")
    if category is not None and category not in CATS:
        raise HTTPException(422, f"unknown category {category} ({', '.join(CATS)})")


# --- the order of one store for one day --------------------------------------------------------------------------
def fallback_lines(cur, store: str, day: dt.date) -> dict[str, int]:
    """Same weekday over the last 4 weeks: demand = units sold (order_lines) + units missing (daily_stock)."""
    cur.execute("""
        WITH d AS (SELECT (%(day)s::date - 7 * k) AS day FROM generate_series(1, 4) AS k),
             sold AS (SELECT day, category, sum(qty) AS sold FROM order_lines
                      WHERE store_id = %(s)s AND day IN (SELECT day FROM d) GROUP BY 1, 2)
        SELECT s.category, avg(COALESCE(sold.sold, 0) + s.missing), count(*)
        FROM daily_stock s JOIN d USING (day) LEFT JOIN sold USING (day, category)
        WHERE s.store_id = %(s)s GROUP BY s.category""", {"day": day, "s": store})
    rows = {c: (float(avg), n) for c, avg, n in cur.fetchall()}
    missing = [c for c in CATS if c not in rows]
    if missing:
        raise HTTPException(503, f"fallback impossible for {store} {day}: no history for {missing}")
    return {c: math.ceil(rows[c][0]) for c in CATS}


def order_for(cur, store: str, day: dt.date) -> dict:
    cur.execute("SELECT category, quantity, run_id FROM suggested_orders WHERE store_id = %s AND day = %s "
                "AND status = 'ready'", (store, day))
    ready = {c: (q, r) for c, q, r in cur.fetchall()}
    fb = fallback_lines(cur, store, day)
    cur.execute("""SELECT DISTINCT ON (category) category, quantity, reason, created_at FROM corrections
                   WHERE store_id = %s AND day = %s ORDER BY category, correction_id DESC""", (store, day))
    corr = {c: {"quantity": q, "reason": r, "at": t.isoformat(timespec="seconds")} for c, q, r, t in cur.fetchall()}
    source = "model" if all(c in ready for c in CATS) else "fallback"
    lines = []
    for c in CATS:
        base = ready[c][0] if source == "model" else fb[c]
        lines.append({"category": c, "model": ready.get(c, (None,))[0], "fallback": fb[c],
                      "correction": corr.get(c), "quantity": corr[c]["quantity"] if c in corr else base})
    cur.execute("""SELECT run_id, status, failed_step, message, started_at, finished_at FROM pipeline_runs
                   WHERE business_day = %s ORDER BY run_id DESC LIMIT 1""", (day - dt.timedelta(days=1),))
    r = cur.fetchone()
    pipeline = None if r is None else {
        "run_id": r[0], "status": r[1], "failed_step": r[2], "message": r[3],
        "started_at": r[4].isoformat(timespec="seconds"),
        "seconds": round((r[5] - r[4]).total_seconds(), 2) if r[5] else None}
    cur.execute("SELECT source, published_at, trigger FROM published_orders WHERE store_id = %s AND day = %s",
                (store, day))
    p = cur.fetchone()
    published = None if p is None else {"source": p[0], "at": p[1].isoformat(timespec="seconds"), "trigger": p[2]}
    return {"store": store, "day": day.isoformat(), "source": source, "lines": lines, "pipeline": pipeline,
            "published": published}


def fallback_reason(pipeline: dict | None) -> str:
    if pipeline is None:
        return "no pipeline run for this evening"
    if pipeline["status"] == "running":
        return f"the pipeline (run {pipeline['run_id']}) was still running at the deadline"
    if pipeline["status"] == "failed":
        return f"the pipeline (run {pipeline['run_id']}) stopped at '{pipeline['failed_step']}': {pipeline['message']}"
    return "the pipeline's order was not ready"


# --- publish: order + outbox in one transaction ------------------------------------------------------------------
def publish_store(store: str, day: dt.date, trigger: str) -> dict:
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        o = order_for(cur, store, day)
        reason = "" if o["source"] == "model" else fallback_reason(o["pipeline"])
        lines = [{"category": l["category"], "quantity": l["quantity"], "model": l["model"],
                  "fallback": l["fallback"], "corrected": l["correction"] is not None} for l in o["lines"]]
        cur.execute("""INSERT INTO published_orders (store_id, day, source, reason, lines, trigger)
                       VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (store_id, day) DO NOTHING
                       RETURNING published_at""", (store, day, o["source"], reason, Jsonb(lines), trigger))
        row = cur.fetchone()
        if row is None:                                   # already published: nothing new, nothing sent
            return {"store": store, "status": "already_published", "source": (o["published"] or {}).get("source")}
        key = f"{store}:{day.isoformat()}"
        payload = {"key": key, "store": store, "day": day.isoformat(), "source": o["source"], "reason": reason,
                   "lines": lines, "trigger": trigger, "published_at": row[0].isoformat()}
        cur.execute("INSERT INTO outbox (key, payload) VALUES (%s, %s)", (key, Jsonb(payload)))
    log(f"published {key} ({o['source']}, {trigger}): "
        + ", ".join(f"{l['category']}={l['quantity']}" for l in lines) + (f" | {reason}" if reason else ""))
    return {"store": store, "status": "published", "source": o["source"], "reason": reason}


def publish_all(day: dt.date, trigger: str, stores: list[str] | None = None) -> dict:
    t0 = time.perf_counter()
    results = [publish_store(s, day, trigger) for s in (stores or STORES)]
    ms = round((time.perf_counter() - t0) * 1000, 1)
    metrics.record(ms, recent={"publish": day.isoformat(), "trigger": trigger, "ms": ms})
    return {"day": day.isoformat(), "trigger": trigger, "ms": ms, "results": results}


# --- background threads: the 20:00 deadline and the outbox relay -------------------------------------------------
def deadline_loop() -> None:
    """At PUBLISH_AT (container time, Europe/Paris), publish tomorrow's orders for every store."""
    last = None
    while True:
        now = dt.datetime.now()
        if now.strftime("%H:%M") == PUBLISH_AT and last != now.date():
            last = now.date()
            try:
                res = publish_all(tomorrow(), "schedule")
                state["last_deadline"] = {"at": now.isoformat(timespec="seconds"), **res}
                log(f"{PUBLISH_AT} deadline: {res['results']} in {res['ms']} ms")
            except Exception as e:                                # noqa: BLE001
                log(f"{PUBLISH_AT} deadline FAILED: {type(e).__name__}: {e}")
        time.sleep(1)                                     # the deadline fires within 1 s of PUBLISH_AT


def relay_loop() -> None:
    """Outbox -> queue. A row is marked sent only after it is in the queue (at least once; notify dedups by key)."""
    q = redis.Redis.from_url(QUEUE_URL, socket_timeout=3)
    while True:
        try:
            with psycopg.connect(DB) as conn, conn.cursor() as cur:
                cur.execute("""SELECT id, key, payload, created_at FROM outbox WHERE sent_at IS NULL ORDER BY id
                               LIMIT 100 FOR UPDATE SKIP LOCKED""")
                for oid, key, payload, created in cur.fetchall():
                    q.lpush(QUEUE, json.dumps(payload))
                    cur.execute("UPDATE outbox SET sent_at = now() WHERE id = %s RETURNING sent_at", (oid,))
                    lag = (cur.fetchone()[0] - created).total_seconds() * 1000
                    state["relayed"] += 1
                    log(f"relay: {key} in the queue {lag:.0f} ms after publish")
            state.update(relay_ok=True, relay_detail=f"{state['relayed']} orders relayed")
        except Exception as e:                                    # noqa: BLE001 - retry on the next loop
            state.update(relay_ok=False, relay_detail=f"waiting: {type(e).__name__}")
        time.sleep(0.5)


app = FastAPI(title="Popote restock: tomorrow's fresh order, sent at 20:00")


@app.on_event("startup")
def start_threads() -> None:
    threading.Thread(target=deadline_loop, daemon=True).start()
    threading.Thread(target=relay_loop, daemon=True).start()
    log(f"restock up: business day {BUSINESS_DAY}, orders for {tomorrow()}, deadline {PUBLISH_AT}")


# --- API ---------------------------------------------------------------------------------------------------------
class Correction(BaseModel):
    store: str
    day: dt.date
    category: str
    quantity: int = Field(ge=0, le=10000)
    reason: str = ""


@app.get("/")
def screen():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health")
def health():
    return {"ok": True, "service": "restock", "version": "1.0", "business_day": BUSINESS_DAY.isoformat(),
            "orders_for": tomorrow().isoformat(), "deadline": PUBLISH_AT}


@app.get("/metrics")
def get_metrics():
    return metrics.snapshot(deps=[{"name": "queue relay", "ok": state["relay_ok"], "detail": state["relay_detail"]}],
                            last_deadline=state["last_deadline"])


@app.get("/orders/{store}/{day}")
def get_order(store: str, day: dt.date):
    check(store)
    t0 = time.perf_counter()
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        out = order_for(cur, store, day)
    metrics.record((time.perf_counter() - t0) * 1000)
    return out


@app.get("/orders/{store}")
def get_tomorrow(store: str):
    return get_order(store, tomorrow())


@app.get("/orders/{store}/{day}/why")
def why(store: str, day: dt.date):
    """Read only: the numbers behind each line of the order, for the screen's "Why this number?".
    The same rules as the pipeline and the fallback (newsvendor.py, fallback.py, copied at build time):
    demand of the last 8 same weekdays (units sold + units asked for but missing), the costs per unit, the
    model's quantile and the usual amount (mean of the last 4, rounded up)."""
    from evaluation import prices_and_costs
    from fallback import fallback_quantity
    from newsvendor import order_quantity
    check(store)
    days = [day - dt.timedelta(weeks=k) for k in range(8, 0, -1)]                # oldest first
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT s.day, s.category, COALESCE(l.sold, 0), s.missing
            FROM daily_stock s
            LEFT JOIN (SELECT day, category, sum(qty) AS sold FROM order_lines
                       WHERE store_id = %(s)s AND day = ANY(%(d)s) GROUP BY 1, 2) l USING (day, category)
            WHERE s.store_id = %(s)s AND s.day = ANY(%(d)s) ORDER BY s.day""", {"s": store, "d": days})
        hist = {c: [] for c in CATS}
        for d, c, sold, missing in cur.fetchall():
            hist[c].append({"day": d.isoformat(), "sold": int(sold), "missing": int(missing),
                            "demand": int(sold) + int(missing)})
        order = order_for(cur, store, day)
    costs = prices_and_costs()
    lines = []
    for l in order["lines"]:
        c, h = l["category"], hist[l["category"]]
        demand = [x["demand"] for x in h]
        k = costs[c]
        lines.append({"category": c, "history": h, "price": k["price"], "cost_missing": round(k["cu"], 2),
                      "cost_thrown": round(k["co"], 2), "ratio": round(k["ratio"], 3),
                      "rule_suggestion": order_quantity(demand, k["ratio"]) if len(demand) == 8 else None,
                      "rule_usual": fallback_quantity(demand) if demand else None,
                      "model": l["model"], "usual": l["fallback"], "quantity": l["quantity"],
                      "correction": l["correction"]})
    return {"store": store, "day": day.isoformat(), "source": order["source"],
            "published": order["published"], "lines": lines}


@app.post("/corrections", status_code=201)
def correct(c: Correction):
    check(c.store, c.category)
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM published_orders WHERE store_id = %s AND day = %s", (c.store, c.day))
        if cur.fetchone():
            raise HTTPException(409, f"the order of {c.store} for {c.day} already left for the supplier")
        cur.execute("""INSERT INTO corrections (store_id, day, category, quantity, reason) VALUES (%s, %s, %s, %s, %s)
                       RETURNING correction_id, created_at""", (c.store, c.day, c.category, c.quantity, c.reason))
        cid, at = cur.fetchone()
        order = order_for(cur, c.store, c.day)
    log(f"correction {cid}: {c.store} {c.day} {c.category} -> {c.quantity} ({c.reason or 'no reason'})")
    return {"correction_id": cid, "at": at.isoformat(timespec="seconds"), "order": order}


@app.post("/publish")
def publish(day: dt.date | None = None, store: str | None = None):
    if store:
        check(store)
    return publish_all(day or tomorrow(), "manual", [store] if store else None)


@app.get("/messages")
def messages(store: str | None = None, since: int = 0):
    """The manager's messages, read from notify (the screen polls this)."""
    params = {"since": since} | ({"recipient": f"manager-{store}"} if store else {})
    try:
        return httpx.get(f"{NOTIFY_URL}/notifications", params=params, timeout=2).json()
    except Exception as e:                                        # noqa: BLE001
        return {"notifications": [], "error": f"notify unreachable: {type(e).__name__}"}


# --- the dashboard (read by the hub's Restock panel) --------------------------------------------------------------
_EVAL = {"at": 0.0, "value": None}


@app.get("/dashboard")
def dashboard():
    """Everything the hub shows: model vs fallback, share of fallback orders, pipeline runs, tonight's orders."""
    from evaluation import evaluate
    t0 = time.perf_counter()
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        if time.time() - _EVAL["at"] > 30:              # the history changes once a day: recompute every 30 s
            _EVAL.update(at=time.time(), value=evaluate(cur))
        cur.execute("""SELECT count(*), count(*) FILTER (WHERE source = 'fallback') FROM published_orders""")
        n_pub, n_fb = cur.fetchone()
        cur.execute("""SELECT run_id, business_day, trigger, status, failed_step, message, started_at,
                              extract(epoch FROM finished_at - started_at)
                       FROM pipeline_runs ORDER BY run_id DESC LIMIT 8""")
        runs = [{"run_id": r[0], "business_day": r[1].isoformat(), "trigger": r[2], "status": r[3],
                 "failed_step": r[4], "message": r[5], "started_at": r[6].isoformat(timespec="seconds"),
                 "seconds": round(float(r[7]), 2) if r[7] is not None else None} for r in cur.fetchall()]
        tonight = [order_for(cur, s, tomorrow()) for s in STORES]
    ms = round((time.perf_counter() - t0) * 1000, 1)
    metrics.record(ms)
    return {"orders_for": tomorrow().isoformat(), "deadline": PUBLISH_AT, "evaluation": _EVAL["value"],
            "published": {"orders": n_pub, "fallback": n_fb,
                          "fallback_share_pct": round(100 * n_fb / n_pub, 1) if n_pub else None},
            "pipeline_runs": runs,
            "tonight": [{"store": o["store"], "source": o["source"], "published": o["published"],
                         "lines": [{"category": l["category"], "quantity": l["quantity"]} for l in o["lines"]]}
                        for o in tonight],
            "ms": ms}
