"""Fake order traffic: a stress test you pilot from the Control Room (the Traffic panel) or with
GET/POST /traffic (CONTRACTS.md, section 10).

Fake orders arrive at random like real ones (a Poisson process: on average `rate_per_min` a minute,
times `surge` during a surge), each for a random customer of world/ (weighted like the simulation:
who ordered a lot lately orders more), at that customer's store, with 1 to 8 random products. They go
to the same place as the city's orders: POST {ORDERS_URL}/orders. Their ids start with "T-" (then a
run tag, new at every hub start so a restart never reuses an id, then a number): T-7Q2-0001.

Nothing here can hurt the room: off by default, its own HTTP client (the panels' polling never waits
behind a surge), at most MAX_IN_FLIGHT orders waiting for an answer (beyond that the hub refuses to make
more and counts them as failed), 2 s timeout. No orders service, or a broken one: the orders fail and
are counted, the hub goes on.
"""
import asyncio
import math
import random
import string
import time
from collections import deque

import httpx

SURGE_S = 60             # a surge lasts one minute (a Friday rush, a TV ad), then back to x1
MAX_RATE_PER_MIN = 6000
MAX_SURGE = 50.0
MAX_IN_FLIGHT = 200      # orders waiting for an answer; more = refused by the hub itself
TIMEOUT_S = 2.0          # like the city's orders (fire and forget, 2 s)
TICK_S = 0.05
WINDOW_S = 60            # p50 / p95 over the last minute
HISTORY_S = 120          # per-second counts kept for the panel's chart and the notebooks


def _run_tag():
    digits = string.digits + string.ascii_uppercase
    n, tag = int(time.time()) % (36 ** 3), ""
    for _ in range(3):
        n, d = divmod(n, 36)
        tag = digits[d] + tag
    return tag


class Traffic:
    def __init__(self, sim, products, orders_service):
        self.sim, self.products, self.orders = sim, products, orders_service
        self.rng = random.Random()             # NOT the simulation's seeded generator: the city stays the same
        self.who = list(sim.who)               # every customer but the protected ones (Ines)
        self.cum = []
        total = 0
        for w in sim.weights:
            total += w
            self.cum.append(total)
        self.tag = _run_tag()
        self.on, self.rate_per_min = False, 60
        self.surge, self.surge_until = 1.0, 0.0
        self.n = 0
        self.made = self.sent = self.failed = self.duplicates = self.in_flight = 0
        self.why = {}                          # failure reason -> count
        self.last_error = None
        self.lat = deque()                     # (t, ms) of every answer, last WINDOW_S
        self.recent = deque(maxlen=40)         # the last fake orders, for the map and the feed
        self.per_s = deque(maxlen=HISTORY_S)   # [t, made, sent, failed] per real second
        self.tasks = set()
        self.client = httpx.AsyncClient(limits=httpx.Limits(max_connections=64, max_keepalive_connections=32))

    # ---------- the knobs ----------
    def surge_now(self, now=None):
        if self.surge > 1 and (now or time.time()) >= self.surge_until:
            self.surge = 1.0
        return self.surge

    def set(self, on=None, rate_per_min=None, surge=None, surge_s=None):
        if rate_per_min is not None:
            self.rate_per_min = int(rate_per_min)
        if surge is not None:
            self.surge = float(surge)
            self.surge_until = time.time() + (surge_s or SURGE_S) if self.surge > 1 else 0.0
            if self.surge > 1 and on is None:
                on = True                      # a surge on a quiet room: the rush starts now
        if on is not None:
            self.on = bool(on)

    def rate_now(self):
        return self.rate_per_min * self.surge_now() if self.on else 0.0

    # ---------- the loop ----------
    async def run(self):
        next_at, lam = None, 0.0
        while True:
            await asyncio.sleep(TICK_S)
            now = time.time()
            self._second(now)
            rate = self.rate_now() / 60          # orders per second
            if rate <= 0:
                next_at, lam = None, 0.0
                continue
            if next_at is None or rate != lam:   # a new rate: the next arrival is drawn again
                lam, next_at = rate, now + self.rng.expovariate(rate)
            fired = 0
            while next_at <= now and fired < 2000:
                self.fire()
                fired += 1
                next_at += self.rng.expovariate(lam)
            if next_at <= now:                   # the loop was stuck a long time: don't catch up
                next_at = now + self.rng.expovariate(lam)

    def _second(self, now):
        sec = int(now)
        if not self.per_s or self.per_s[-1][0] != sec:
            self.per_s.append([sec, 0, 0, 0])

    def _count(self, i):
        self._second(time.time())
        self.per_s[-1][i] += 1

    def fire(self):
        self.n += 1
        self.made += 1
        self._count(1)
        cid = self.rng.choices(self.who, cum_weights=self.cum)[0]
        c = self.sim.customers[cid]
        items = self.rng.sample(self.products, self.rng.randint(1, 8))
        oid = f"T-{self.tag}-{self.n:04d}"
        body = {"order_id": oid, "customer_id": cid, "store_id": c["store"],
                "items": [p["name"] for p in items], "total_eur": round(sum(p["price_eur"] for p in items), 2)}
        rec = {"id": oid, "at": time.strftime("%H:%M:%S"), "t": round(time.time(), 2), "customer_id": cid,
               "first_name": c["first_name"], "store": c["store"], "dest": c["node"],
               "items": len(items), "total_eur": body["total_eur"], "status": "sending", "ms": None}
        self.recent.append(rec)
        if not self.orders.url:
            return self._fail(rec, "no orders service (ORDERS_URL not set)")
        if self.in_flight >= MAX_IN_FLIGHT:
            return self._fail(rec, f"hub limit: {MAX_IN_FLIGHT} orders already waiting for an answer")
        self.in_flight += 1
        task = asyncio.create_task(self._post(body, rec))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _post(self, body, rec):
        t0 = time.perf_counter()
        try:
            r = await self.client.post(f"{self.orders.url}/orders", json=body, timeout=TIMEOUT_S)
            ms = (time.perf_counter() - t0) * 1000
            rec["ms"] = round(ms, 1)
            self.lat.append((time.time(), ms))
            if r.status_code < 300:
                self.sent += 1
                self._count(2)
                status = "queued"
                try:
                    status = r.json().get("status", status)
                except ValueError:
                    pass
                rec["status"] = status
                if status == "duplicate":
                    self.duplicates += 1
            else:
                self._fail(rec, f"orders said {r.status_code}")
        except httpx.TimeoutException as e:
            self._fail(rec, f"no answer within {TIMEOUT_S:.0f} s ({type(e).__name__})")
        except Exception as e:               # down, name unknown, connection refused...
            self._fail(rec, f"orders did not answer ({type(e).__name__})")
        finally:
            self.in_flight -= 1

    def _fail(self, rec, why):
        self.failed += 1
        self._count(3)
        self.why[why] = self.why.get(why, 0) + 1
        self.last_error = why
        rec["status"], rec["why"] = "failed", why

    # ---------- what the hub shows ----------
    def latency(self):
        cut = time.time() - WINDOW_S
        while self.lat and self.lat[0][0] < cut:
            self.lat.popleft()
        if not self.lat:
            return None, None
        ms = sorted(m for _, m in self.lat)
        pick = lambda q: round(ms[min(len(ms) - 1, int(q * len(ms)))], 1)   # noqa: E731
        return pick(0.50), pick(0.95)

    def state(self, history=True):
        now = time.time()
        surge = self.surge_now(now)
        p50, p95 = self.latency()
        out = {"on": self.on, "rate_per_min": self.rate_per_min, "surge": surge,
               "sent": self.sent, "failed": self.failed,
               "made": self.made, "in_flight": self.in_flight, "duplicates": self.duplicates,
               "rate_now_per_min": round(self.rate_now(), 1),
               "surge_left_s": math.ceil(max(0.0, self.surge_until - now)) if surge > 1 else 0,
               "p50_ms": p50, "p95_ms": p95, "window_s": WINDOW_S,
               "target": f"{self.orders.url}/orders" if self.orders.url else None,
               "last_error": self.last_error, "why_failed": dict(self.why),
               "id_prefix": f"T-{self.tag}-"}
        if history:
            done = [s for s in self.per_s if s[0] < int(now)]   # whole seconds only
            out["per_s"] = [{"t": t, "made": m, "sent": s, "failed": f} for t, m, s, f in done]
        return out

    def brief(self):
        """What the page needs twice a second (in the sim stream): the counters and the last orders."""
        out = self.state(history=False)
        done = [s for s in self.per_s if s[0] < int(time.time())][-60:]
        out["per_s"] = [[m, s, f] for _, m, s, f in done]
        out["recent"] = [{k: v for k, v in r.items() if k != "why"} for r in list(self.recent)[-24:]]
        return out
