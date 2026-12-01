"""notify: sends tomorrow's order to the supplier and tells the store manager (from the course lab's notify).

A consumer (thread) reads the queue q:orders that restock's relay fills:
  - "supplier": one log line per order (in production: the supplier's EDI or e-mail)
  - the store manager (recipient manager-S1...): "order sent", or an ALERT when the fallback was sent, with why
The relay delivers at least once; the key store + day is remembered in Redis (SET orders:seen), so an order seen
twice is sent once.

  GET /notifications?recipient=manager-S1&since=40   POLLING: messages since id 40 (the restock screen uses it)
  GET /stream?recipient=manager-S1                    PUSH: server-sent events, one line per new message
  POST /notify                                        a message by hand (same as the lab)
  GET /health, /metrics                               for the hub

Messages are kept in memory (as in the lab): a restart forgets them, the orders themselves are in Postgres.
"""
import asyncio
import json
import os
import threading
import time
from collections import deque

import redis
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from metrics import log, metrics

QUEUE_URL = os.environ.get("QUEUE_URL", "redis://queue:6379/0")
QUEUE, SEEN = "q:orders", "orders:seen"
NAMES = {"bread": "bread", "fruit_veg": "fruit & veg", "dairy": "dairy"}

NOTES = deque(maxlen=5000)       # every message, oldest first
STREAMS = {}                     # recipient -> set of asyncio queues, one per open connection ("*" = everyone)
LOOP = {"loop": None}
state = {"next_id": 1, "orders": 0, "fallbacks": 0, "duplicates": 0, "queue_ok": False, "queue_detail": "starting"}
lock = threading.Lock()


def add_note(recipient, title, body, key=None, alert=False):
    with lock:
        note = {"id": state["next_id"], "at": time.strftime("%H:%M:%S"), "recipient": recipient, "key": key,
                "title": title, "body": body, "alert": alert}
        state["next_id"] += 1
        NOTES.append(note)
    for q in STREAMS.get(recipient, set()) | STREAMS.get("*", set()):
        if LOOP["loop"]:
            LOOP["loop"].call_soon_threadsafe(q.put_nowait, note)
    log(f"{'ALERT ' if alert else ''}-> {recipient}: {title} | {body}")
    return note


def handle(order: dict, r: redis.Redis) -> None:
    if not r.sadd(SEEN, order["key"]):                      # already handled: never twice
        state["duplicates"] += 1
        log(f"duplicate {order['key']} ignored")
        return
    lines = ", ".join(f"{NAMES[l['category']]} {l['quantity']}" for l in order["lines"])
    lag_ms = None
    try:
        from datetime import datetime
        lag_ms = (datetime.now().astimezone() - datetime.fromisoformat(order["published_at"])).total_seconds() * 1000
    except Exception:                                       # noqa: BLE001
        pass
    log(f"SUPPLIER <- order {order['key']} ({order['source']}): {lines}"
        + (f" [{lag_ms:.0f} ms after publish]" if lag_ms is not None else ""))
    state["orders"] += 1
    manager = f"manager-{order['store']}"
    if order["source"] == "fallback":
        state["fallbacks"] += 1
        add_note(manager, f"Fallback order sent for {order['day']}",
                 f"{lines}. The forecast was not used: {order['reason']}", order["key"], alert=True)
    else:
        corrected = [NAMES[l["category"]] for l in order["lines"] if l["corrected"]]
        add_note(manager, f"Order sent for {order['day']}",
                 lines + (f" (your corrections: {', '.join(corrected)})" if corrected else ""), order["key"])


def consume() -> None:
    """Blocking read of the queue; reconnects when the queue is down."""
    while True:
        try:
            r = redis.Redis.from_url(QUEUE_URL, socket_timeout=10)
            r.ping()
            state.update(queue_ok=True, queue_detail="reading q:orders")
            while True:
                item = r.brpop(QUEUE, timeout=5)
                if item:
                    t0 = time.perf_counter()
                    handle(json.loads(item[1]), r)
                    metrics.record((time.perf_counter() - t0) * 1000)
        except Exception as e:                              # noqa: BLE001
            state.update(queue_ok=False, queue_detail=f"down: {type(e).__name__}")
            time.sleep(2)


app = FastAPI(title="Popote notify: the supplier and the store managers")


@app.on_event("startup")
async def start():
    LOOP["loop"] = asyncio.get_running_loop()
    threading.Thread(target=consume, daemon=True).start()


@app.get("/health")
def health():
    return {"ok": True, "service": "notify", "version": "2.0", "session": 3, "where": "laptop"}


@app.get("/metrics")
def get_metrics():
    return metrics.snapshot(deps=[{"name": "queue", "ok": state["queue_ok"], "detail": state["queue_detail"]}],
                            notifications=len(NOTES), orders=state["orders"], fallbacks=state["fallbacks"],
                            duplicates=state["duplicates"])


class Note(BaseModel):
    recipient: str
    title: str
    body: str = ""
    key: str | None = None
    alert: bool = False


@app.post("/notify", status_code=202)
def notify(n: Note):
    note = add_note(n.recipient, n.title, n.body, n.key, n.alert)
    return {"id": note["id"], "queued_at": note["at"]}


@app.get("/notifications")
def notifications(recipient: str | None = None, since: int = 0, limit: int = 50):
    found = [n for n in list(NOTES) if n["id"] > since and (recipient is None or n["recipient"] == recipient)]
    return {"notifications": found[-limit:]}


@app.get("/stream")
async def stream(request: Request, recipient: str = "*"):
    """Push: keep the connection open, write each new message as one 'data: {...}' line."""
    q = asyncio.Queue()
    STREAMS.setdefault(recipient, set()).add(q)

    async def lines():
        try:
            yield ": connected\n\n"
            while not await request.is_disconnected():
                try:
                    note = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(note)}\n\n"
                except asyncio.TimeoutError:
                    yield ": still here\n\n"
        finally:
            STREAMS[recipient].discard(q)
    return StreamingResponse(lines(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
