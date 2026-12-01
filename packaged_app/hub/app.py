"""hub: the Popote Control Room. One page, the simulated city, and the doors to every service.

  GET  /                         the Control Room (static/index.html, plain HTML + JS + SVG, no internet)
  GET  /api/config               the panels and services, which ones are built (configured)
  GET  /api/status               health, metrics and 3 minutes of history of every service
  *    /api/svc/<name>/<path>    forwards to that service (CHURN_URL...): the page never calls a service directly
                                 (a request that accepts text/event-stream is relayed as a stream: the
                                 Phone panel keeps ONE line open on /api/svc/notify/stream, push)
  GET  /api/world/...            the city, customers, products (read-only)
  GET  /api/sim/...              the live simulation: snapshot, stream (server-sent events), orders, events
  POST /api/preview/chat, GET /api/preview/search   stand-ins for the Preview switch
  GET  /traffic  POST /traffic   the fake order traffic (traffic.py): on/off, rate, surge, counters
  GET  /health  GET /metrics

The simulation (world/sim.py) runs in here, so the room is alive even when no student service exists.
Contracts: CONTRACTS.md. Which services exist: services.json + the *_URL variables.
"""
import asyncio
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import preview
from registry import Service, load_services, poll_forever
from traffic import MAX_RATE_PER_MIN, MAX_SURGE, Traffic

HERE = Path(__file__).parent
WORLD = Path(os.environ.get("WORLD_DIR", "/world"))
sys.path.insert(0, str(WORLD))
from sim import Sim  # noqa: E402  (lives in /world)

SIM_SPEED = float(os.environ.get("SIM_SPEED", 15))
SESSIONS, SERVICES = load_services(HERE / "services.json")
# Anti-waste restocking: no `orders` service in our product, the city's live orders go nowhere (url None).
NO_ORDERS = Service("orders", None, 4, "orders", "not part of this product")
sim = Sim(WORLD, speed=SIM_SPEED)
CITY = json.loads((WORLD / "data" / "city.json").read_text())
PRODUCTS = json.loads((WORLD / "data" / "products.json").read_text())["products"]
CUSTOMER_INDEX = [[c["id"], c["name"], c["district"], c["store"]] for c in sim.customers.values()]
started = time.time()
stats = {"proxied": 0, "proxy_errors": 0, "streams": 0, "orders_posted": 0, "orders_post_failed": 0}
posting = set()      # the POST /orders in flight: keep a reference, or asyncio may drop a task half-way
traffic = Traffic(sim, PRODUCTS, SERVICES.get("orders", NO_ORDERS))   # fake orders, off until someone turns them on


async def run_sim(client):
    """Move the world forward 5 times a second. Forward new live orders to `orders` if it exists."""
    last, sent = time.perf_counter(), sim.n_orders
    orders = SERVICES.get("orders", NO_ORDERS)
    while True:
        await asyncio.sleep(0.2)
        now = time.perf_counter()
        sim.step(min(now - last, 1.0))
        last = now
        if not orders.url:
            sent = sim.n_orders
        while sent < sim.n_orders:
            sent += 1
            o = sim.orders.get(f"L-{sent:04d}")
            if o:
                body = {"order_id": o["id"], "customer_id": o["customer_id"], "store_id": o["store"],
                        "items": o["items"], "total_eur": o["total_eur"]}
                task = asyncio.create_task(fire_and_forget(client, f"{orders.url}/orders", body))
                posting.add(task)
                task.add_done_callback(posting.discard)


async def fire_and_forget(client, url, body):
    try:
        r = await client.post(url, json=body, timeout=2)
        ok = r.status_code < 500
    except Exception as e:
        r, ok = e, False
    if ok:
        stats["orders_posted"] += 1
    else:   # not retried (fire and forget), but counted in /metrics and logged: a lost order leaves a trace
        stats["orders_post_failed"] += 1
        status = r.status_code if isinstance(r, httpx.Response) else f"{type(r).__name__} {r}"
        print(f"{time.strftime('%H:%M:%S')} POST /orders {body['order_id']} failed: {status}", flush=True)


@asynccontextmanager
async def lifespan(app):
    client = httpx.AsyncClient()
    app.state.client = client
    tasks = [asyncio.create_task(poll_forever(SERVICES, client)), asyncio.create_task(run_sim(client)),
             asyncio.create_task(traffic.run())]
    yield
    for t in tasks:
        t.cancel()
    await client.aclose()
    await traffic.client.aclose()


app = FastAPI(title="Popote Control Room (hub)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    return {"ok": True, "service": "hub", "version": "1.0", "where": "laptop", "sim_clock": sim.clock_text()}


@app.get("/metrics")
def metrics():
    return {"service": "hub", "uptime_s": round(time.time() - started), "requests": stats["proxied"],
            "errors": stats["proxy_errors"], "p50_ms": None, "p95_ms": None,
            "sim": sim.snapshot()["counters"], "streams_open": stats["streams"],
            "orders_posted": stats["orders_posted"], "orders_post_failed": stats["orders_post_failed"],
            "traffic": traffic.state(history=False)}


# ---------- fake order traffic (traffic.py, CONTRACTS.md section 10) ----------
class TrafficKnobs(BaseModel):
    on: bool | None = None
    rate_per_min: int | None = Field(None, ge=0, le=MAX_RATE_PER_MIN)
    surge: float | None = Field(None, ge=1, le=MAX_SURGE)
    surge_s: float | None = Field(None, gt=0, le=600)


@app.get("/traffic")
def traffic_get():
    return traffic.state()


@app.post("/traffic")
def traffic_post(knobs: TrafficKnobs):
    traffic.set(**knobs.model_dump())
    s = traffic.state()
    print(f"{time.strftime('%H:%M:%S')} traffic: on={s['on']} rate={s['rate_per_min']}/min surge=x{s['surge']:g}",
          flush=True)
    return s


@app.get("/api/config")
def config():
    return {"lab": os.environ.get("LAB", ""), "sessions": SESSIONS, "sim_speed": SIM_SPEED,
            "services": [{k: v for k, v in s.to_json().items() if k in ("name", "session", "panel", "role",
                                                                          "provided", "configured")}
                         for s in SERVICES.values()]}


@app.get("/api/status")
def status():
    return {"now": time.strftime("%H:%M:%S"), "uptime_s": round(time.time() - started),
            "hub": {"proxied": stats["proxied"], "proxy_errors": stats["proxy_errors"],
                    "streams_open": stats["streams"], "sim_clock": sim.clock_text()},
            "services": [s.to_json() for s in SERVICES.values()]}


@app.api_route("/api/svc/{name}/{path:path}", methods=["GET", "POST"])
async def forward(name: str, path: str, request: Request):
    s = SERVICES.get(name)
    if s is None or not s.url:
        session = s.session if s else None
        return JSONResponse({"detail": f"{name} is not built yet", "session": session}, status_code=503)
    stats["proxied"] += 1
    if request.method == "GET" and "text/event-stream" in request.headers.get("accept", ""):
        return await forward_stream(name, f"{s.url}/{path}", request)
    try:
        r = await request.app.state.client.request(
            request.method, f"{s.url}/{path}", params=request.query_params, content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")}, timeout=30)
    except httpx.HTTPError as e:
        stats["proxy_errors"] += 1
        return JSONResponse({"detail": f"{name} did not answer: {type(e).__name__} {e}"}, status_code=502)
    return Response(r.content, status_code=r.status_code,
                    media_type=r.headers.get("content-type", "application/json"))


async def forward_stream(name, url, request):
    """Relay a service's server-sent events (notify's GET /stream) as they come, without waiting for an end.
    If the service answers anything else (no /stream in that lab: 404), pass that answer on as it is:
    the page then falls back to asking (polling)."""
    client = request.app.state.client
    req = client.build_request("GET", url, params=request.query_params, headers={"accept": "text/event-stream"},
                               timeout=httpx.Timeout(5.0, read=None))     # an open line may stay quiet for a while
    try:
        r = await client.send(req, stream=True)
    except httpx.HTTPError as e:
        stats["proxy_errors"] += 1
        return JSONResponse({"detail": f"{name} did not answer: {type(e).__name__} {e}"}, status_code=502)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("text/event-stream"):
        body = await r.aread()
        await r.aclose()
        return Response(body, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))

    async def relay():
        stats["streams"] += 1
        try:
            async for chunk in r.aiter_raw():
                yield chunk
        except httpx.HTTPError:
            stats["proxy_errors"] += 1      # the service went away: the page reconnects or falls back
        finally:
            stats["streams"] -= 1
            await r.aclose()
    return StreamingResponse(relay(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- the world (read-only) ----------
@app.get("/api/world/city")
def world_city():
    return CITY


@app.get("/api/world/customers")
def world_customers(q: str = "", limit: int = 20):
    q = q.lower().strip()
    found = [c for c in CUSTOMER_INDEX if q in c[0].lower() or q in c[1].lower()] if q else CUSTOMER_INDEX
    return {"customers": [{"id": i, "name": n, "district": d, "store": s} for i, n, d, s in found[:limit]]}


@app.get("/api/world/customer_index")
def world_customer_index():
    """Every customer as [id, name, district, store]: the page uses it to put names on ids."""
    return CUSTOMER_INDEX


@app.get("/api/world/customers/{cid}")
def world_customer(cid: str):
    if cid not in sim.customers:
        raise HTTPException(404, f"no customer {cid}")
    return sim.customers[cid]


@app.get("/api/world/products")
def world_products():
    return {"products": PRODUCTS}


# ---------- the live simulation ----------
@app.get("/api/sim/snapshot")
def sim_snapshot():
    return sim.snapshot()


@app.get("/api/sim/stream")
async def sim_stream(request: Request):
    async def snapshots():
        stats["streams"] += 1
        try:
            while not await request.is_disconnected():
                snap = {**sim.snapshot(), "traffic": traffic.brief()}
                yield f"data: {json.dumps(snap, separators=(',', ':'))}\n\n"
                await asyncio.sleep(0.5)
        finally:
            stats["streams"] -= 1
    return StreamingResponse(snapshots(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/sim/orders/{order_id}")
def sim_order(order_id: str):
    info = sim.order_info(order_id)
    if info is None:
        raise HTTPException(404, f"no live order {order_id} (finished orders are forgotten after a while)")
    return info


@app.get("/api/sim/events")
def sim_events(since: int = 0, limit: int = 100):
    return {"events": sim.events_since(since, limit), "queue_depth": sim.snapshot()["counters"]["waiting"],
            "dead_letters": 0}


@app.get("/api/sim/notifications")
def sim_notifications(customer_id: str = None, since: int = 0):
    return {"notifications": [{**n, "id": n["seq"]} for n in sim.notes_since(customer_id, since)]}


@app.get("/api/sim/notifications/stream")
async def sim_notifications_stream(request: Request, customer_id: str = None):
    """Preview of notify's GET /stream: one open line, each new simulated message written into it."""
    async def lines():
        stats["streams"] += 1
        last = sim.seq            # only what is new from now on (the page asks once for what came before)
        try:
            yield ": connected\n\n"
            quiet = 0.0
            while not await request.is_disconnected():
                await asyncio.sleep(0.5)
                new = sim.notes_since(customer_id, last)
                for n in new:
                    last = max(last, n["seq"])
                    yield f"data: {json.dumps({**n, 'id': n['seq']})}\n\n"
                quiet = 0.0 if new else quiet + 0.5
                if quiet >= 15:
                    quiet = 0.0
                    yield ": still here\n\n"
        finally:
            stats["streams"] -= 1
    return StreamingResponse(lines(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ---------- preview stand-ins ----------
@app.post("/api/preview/chat")
async def preview_chat(request: Request):
    body = await request.json()
    return preview.chat(sim, body.get("customer_id", ""), body.get("message", ""))


@app.get("/api/preview/search")
def preview_search(q: str = "", k: int = 8):
    return preview.search(PRODUCTS, q, k)
