"""Which services the Control Room knows, where they are, and how they are doing.

services.json lists the course's services. A service is CONFIGURED when its variable is set
(CHURN_URL=http://churn:8001). A PROVIDED service (legacy, shop: nothing for students to build) whose
variable is not set is not part of this lab: it is left out, not shown as "not built yet". Every 2 seconds the hub asks each configured service GET /health and
GET /metrics (CONTRACTS.md, section 1) and keeps the last 3 minutes for the System panel's sparklines.
"""
import asyncio
import json
import os
import time
from collections import deque

import httpx

POLL_S = 2
HISTORY = 90          # polls kept: 3 minutes
UP_IF_SEEN_WITHIN_S = 6


class Service:
    def __init__(self, name, url, session, panel, role, provided=False):
        self.name, self.url, self.session, self.panel, self.role = name, url, session, panel, role
        self.provided = provided
        self.health, self.metrics, self.error = None, None, None
        self.last_ok, self.ever_ok = 0.0, False
        self.ping_ms = deque(maxlen=HISTORY)   # how long /health took (None = no answer)
        self.p50 = deque(maxlen=HISTORY)       # p50 of real requests, from /metrics
        self.p95 = deque(maxlen=HISTORY)
        self.hit = deque(maxlen=HISTORY)

    def state(self):
        if not self.url:
            return "todo"         # not built yet
        if time.time() - self.last_ok < UP_IF_SEEN_WITHIN_S:
            return "up"
        return "down" if self.ever_ok else "starting"

    def to_json(self):
        return {"name": self.name, "session": self.session, "panel": self.panel, "role": self.role,
                "provided": self.provided, "configured": bool(self.url), "state": self.state(),
                "health": self.health, "metrics": self.metrics, "error": self.error,
                "history": {"ping_ms": list(self.ping_ms), "p50_ms": list(self.p50),
                            "p95_ms": list(self.p95), "cache_hit_rate": list(self.hit)}}


def load_services(path):
    spec = json.loads(path.read_text())
    services = {}
    for s in spec["services"]:
        url = os.environ.get(s["env"], "").strip().rstrip("/") or None
        if url is None and s.get("provided"):
            continue      # lab 1 has legacy and no shop, lab 2 on has shop and no legacy
        services[s["name"]] = Service(s["name"], url, s["session"], s["panel"], s["role"], s.get("provided", False))
    for item in filter(None, os.environ.get("HUB_EXTRA_SERVICES", "").split(",")):
        name, url = item.split("=", 1)
        services[name.strip()] = Service(name.strip(), url.strip().rstrip("/"), None, "system", "extra service")
    return spec["sessions"], services


async def poll_one(s, client):
    start = time.perf_counter()
    try:
        r = await client.get(f"{s.url}/health", timeout=1.5)
        ms = (time.perf_counter() - start) * 1000
        body = r.json()
        ok = r.status_code == 200 and body.get("ok", False)
        s.health, s.error = body, None if ok else f"/health said {r.status_code} {body}"
    except Exception as e:   # not running, crashed, wrong URL, not JSON...
        ok, ms, s.error = False, None, f"{type(e).__name__}: {e or 'no answer within 1.5 s'}"
    if ok:
        s.last_ok, s.ever_ok = time.time(), True
    s.ping_ms.append(round(ms, 1) if ok else None)
    m = None
    if ok:
        try:
            r = await client.get(f"{s.url}/metrics", timeout=1.5)
            m = r.json() if r.status_code == 200 else None
        except Exception:
            m = None
    s.metrics = m
    s.p50.append(m.get("p50_ms") if m else None)
    s.p95.append(m.get("p95_ms") if m else None)
    s.hit.append(m.get("cache_hit_rate") if m else None)


async def poll_forever(services, client):
    while True:
        await asyncio.gather(*(poll_one(s, client) for s in services.values() if s.url))
        await asyncio.sleep(POLL_S)
