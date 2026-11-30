"""The Popote simulation: the city comes alive. Customers order, stores pack, couriers ride the roads,
phones get notifications.

It runs INSIDE the hub (the Control Room), so the room is alive even when no student service exists
yet, or when one is slow or broken. Pure Python, seeded. Popote time runs SPEED times faster than real
time (15: one real minute = 15 Popote minutes, a 12-minute ride takes 48 real seconds). The stores
quiet hours are skipped: at midnight the sim jumps to 11:00 the next day (lunch time).

    sim = Sim(Path("world"))
    sim.step(0.2)            # 0.2 real seconds pass
    sim.snapshot()           # clock, couriers (x, y), active orders (with their route), counters
    sim.order_info("L-0012") # where a live order is (what a route service needs for an ETA)

The couriers follow the shortest paths of world/data/sim_routes.json (computed once by make_city.py).
Your `route` service (session 3) computes its own: that is the job, the sim only animates.
Live orders are numbered L-0001... (the history in customers.json uses O-000001...).
"""
import json
import math
import random
from collections import deque
from datetime import date, timedelta

PROMISED_MIN = 30
OPEN_AT = 11 * 60   # the sim jumps over the quiet hours, from midnight to 11:00 (lunch)
# Orders per Popote minute at each hour (peak at dinner).
ORDERS_PER_MIN = {11: 0.6, 12: 0.9, 13: 0.8, 14: 0.45, 15: 0.4,
                  16: 0.5, 17: 0.75, 18: 1.0, 19: 1.2, 20: 1.15, 21: 0.85, 22: 0.55, 23: 0.4}
PROTECTED = {"C-0042"}  # Ines: the lab-1 stale-profile customer never orders in the sim


class Sim:
    def __init__(self, world_dir, seed=7, speed=15.0, start="17:45", warmup_min=45):
        load = lambda name: json.loads((world_dir / "data" / name).read_text())  # noqa: E731
        self.city = load("city.json")
        self.trees = load("sim_routes.json")["trees"]
        data = load("customers.json")
        self.today = date.fromisoformat(data["today"])
        self.couriers_info = load("couriers.json")["couriers"]
        self.products = load("products.json")["products"]
        self.nodes = self.city["nodes"]
        self.stores = {s["id"]: s for s in self.city["stores"]}
        self.edge_min = {}
        for a, b, m, _kind, _bridge in self.city["edges"]:
            for key in ((a, b), (b, a)):
                self.edge_min[key] = min(m, self.edge_min.get(key, math.inf))
        self.customers = {c["id"]: {"id": c["id"], "first_name": c["first_name"],
                                    "name": f"{c['first_name']} {c['last_name']}", "node": c["home_node"],
                                    "store": c["store"], "district": c["district"]} for c in data["customers"]}
        # Customers who ordered a lot lately order more in the sim too.
        cutoff = (self.today - timedelta(days=90)).isoformat()
        self.who, self.weights = [], []
        for c in data["customers"]:
            if c["id"] not in PROTECTED:
                self.who.append(c["id"])
                self.weights.append(1 + sum(o[1][:10] >= cutoff for o in c["orders"]))

        self.rng = random.Random(seed)
        self.speed = speed
        h, m = map(int, start.split(":"))
        self.clock = h * 60 + m                   # Popote minutes since midnight of the first day
        self.couriers = [{**k, "state": "idle", "node": self.stores[k["store"]]["node"], "path": [],
                          "times": [], "progress": 0.0, "order_id": None} for k in self.couriers_info]
        self.orders = {}                          # live and recently finished orders
        self.waiting = {s: deque() for s in self.stores}
        self.events = deque(maxlen=1000)          # order events (the Orders panel preview)
        self.notes = deque(maxlen=2000)           # phone notifications (the Phone panel preview)
        self.seq = 0
        self.n_orders = 0
        self.durations = deque(maxlen=60)         # minutes from order to door, last 60 deliveries
        self.counters = {"orders": 0, "delivered": 0, "late": 0}
        self.day_index = 0
        step = 0.25
        for _ in range(int(warmup_min / step)):   # start the room in the middle of the evening
            self._advance(step)

    # ---------- time ----------
    def step(self, real_seconds):
        self._advance(real_seconds * self.speed / 60)

    def _advance(self, minutes):
        self.clock += minutes
        if self.clock % 1440 < OPEN_AT:
            self._skip_night()
        if int(self.clock // 1440) != self.day_index:
            self.day_index = int(self.clock // 1440)
            self.counters = {"orders": 0, "delivered": 0, "late": 0}
        hour = int(self.clock // 60) % 24
        if self.rng.random() < ORDERS_PER_MIN.get(hour, 0.3) * minutes:
            self._new_order()
        for o in list(self.orders.values()):
            if o["state"] == "preparing" and self.clock >= o["ready_at"]:
                o["state"] = "waiting"
                self.waiting[o["store"]].append(o["id"])
                self._event(o, "ready", f"packed at {self.stores[o['store']]['name']}, waiting for a courier")
        for k in self.couriers:
            if k["state"] == "idle" and self.waiting[k["store"]]:
                self._dispatch(k, self.orders[self.waiting[k["store"]].popleft()])
            elif k["state"] in ("delivering", "returning"):
                self._ride(k, minutes)
        for oid in [i for i, o in self.orders.items() if o["state"] == "delivered"
                    and self.clock - o["delivered_at"] > 20]:
            del self.orders[oid]

    def _skip_night(self):
        """Jump over the quiet hours, midnight to 11:00 (a 50-minute lab at
        x15 would otherwise spend half its time in an empty city). Live orders keep their durations."""
        jump = (self.clock // 1440) * 1440 + OPEN_AT - self.clock
        self.clock += jump
        for o in self.orders.values():
            for k in ("placed_at", "ready_at", "picked_at", "delivered_at"):
                if k in o:
                    o[k] += jump

    def clock_text(self, minutes=None):
        m = int(self.clock if minutes is None else minutes) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"

    def day_text(self):
        return (self.today + timedelta(days=self.day_index)).strftime("%a %d %b")

    # ---------- orders ----------
    def _new_order(self):
        busy = {o["customer_id"] for o in self.orders.values() if o["state"] != "delivered"}
        cid = self.rng.choices(self.who, weights=self.weights)[0]
        if cid in busy:
            return
        c = self.customers[cid]
        self.n_orders += 1
        items = self.rng.sample(self.products, self.rng.randint(2, 7))
        o = {"id": f"L-{self.n_orders:04d}", "customer_id": cid, "name": c["name"], "first_name": c["first_name"],
             "store": c["store"], "dest": c["node"], "state": "preparing", "placed_at": self.clock,
             "ready_at": self.clock + self.rng.uniform(4, 10), "courier": None, "path": [],
             "items": [p["name"] for p in items], "total_eur": round(sum(p["price_eur"] for p in items), 2)}
        self.orders[o["id"]] = o
        self.counters["orders"] += 1
        store = self.stores[o["store"]]["name"]
        self._event(o, "placed", f"{len(items)} items, {o['total_eur']:.2f} EUR, {store}")
        self._note(o, "Order received", f"Your groceries are being packed at {store}.")

    def _route(self, store, node):
        """Store -> node, following the store's shortest-path tree. Returns the list of nodes."""
        parent = self.trees[store]["parent"]
        path = [node]
        while path[-1] != self.stores[store]["node"]:
            path.append(parent[path[-1]])
        return path[::-1]

    def _start_ride(self, k, path):
        """Ride times = road minutes / courier speed x traffic (heavier at dinner time, random lights)."""
        hour = int(self.clock // 60) % 24
        traffic = self.rng.uniform(1.0, 1.5) * (1.3 if 18 <= hour <= 21 else 1.0)
        k["path"] = path
        k["times"] = [self.edge_min[(a, b)] / k["speed"] * traffic for a, b in zip(path, path[1:])]
        k["progress"] = 0.0

    def _dispatch(self, k, o):
        k["state"], k["order_id"] = "delivering", o["id"]
        self._start_ride(k, self._route(o["store"], o["dest"]))
        o["state"], o["courier"], o["path"], o["picked_at"] = "on_the_way", k["id"], k["path"], self.clock
        eta = self.eta(o)
        o["near_sent"] = eta <= 3
        self._event(o, "picked_up", f"{k['name']} ({k['vehicle']}) picked it up, about {eta:.0f} min")
        self._note(o, f"{k['name']} is on the way", f"Arrives in about {math.ceil(eta)} min.")

    def _ride(self, k, minutes):
        k["progress"] += minutes
        if k["progress"] < sum(k["times"]):
            o = self.orders.get(k["order_id"]) if k["state"] == "delivering" else None
            if o and not o["near_sent"] and self.eta(o) <= 3:
                o["near_sent"] = True
                self._note(o, f"{o['first_name']}, your courier is {math.ceil(self.eta(o))} min away",
                           f"{k['name']} is almost there. Get ready to open the door!")
            return
        k["node"] = k["path"][-1]
        if k["state"] == "delivering":
            o = self.orders[k["order_id"]]
            o["state"], o["delivered_at"] = "delivered", self.clock
            took = self.clock - o["placed_at"]
            self.durations.append(took)
            self.counters["delivered"] += 1
            late = took > PROMISED_MIN
            self.counters["late"] += late
            self._event(o, "delivered", f"in {took:.0f} min" + (f" ({took - PROMISED_MIN:.0f} min late)" if late else ""))
            self._note(o, "Delivered. Bon appetit!", f"Your order arrived in {took:.0f} minutes.")
            k["state"], k["order_id"] = "returning", None
            self._start_ride(k, k["path"][::-1])
        else:
            k["state"], k["path"], k["times"] = "idle", [], []

    def eta(self, o):
        """Minutes until the door, as the sim sees it."""
        if o["state"] == "delivered":
            return 0.0
        k = next((c for c in self.couriers if c["id"] == o["courier"]), None)
        if o["state"] == "on_the_way" and k:
            return max(0.0, sum(k["times"]) - k["progress"])
        ride = self.trees[o["store"]]["dist"][o["dest"]] * 1.4
        return max(0.0, o["ready_at"] - self.clock) + ride + (2 if o["state"] == "waiting" else 0)

    def _event(self, o, kind, detail):
        self.seq += 1
        self.events.append({"seq": self.seq, "at": self.clock_text(), "order_id": o["id"],
                            "customer_id": o["customer_id"], "type": kind, "detail": detail})

    def _note(self, o, title, body):
        self.seq += 1
        self.notes.append({"seq": self.seq, "at": self.clock_text(), "customer_id": o["customer_id"],
                           "order_id": o["id"], "title": title, "body": body})

    # ---------- what the hub shows ----------
    def position(self, k):
        if not k["path"]:
            x, y, _ = self.nodes[k["node"]]
            return x, y, k["node"]
        left = k["progress"]
        for (a, b), t in zip(zip(k["path"], k["path"][1:]), k["times"]):
            if left <= t:
                f = left / t if t else 1
                (x1, y1, _), (x2, y2, _) = self.nodes[a], self.nodes[b]
                return x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, a
            left -= t
        x, y, _ = self.nodes[k["path"][-1]]
        return x, y, k["path"][-1]

    def snapshot(self):
        couriers = []
        for k in self.couriers:
            x, y, _ = self.position(k)
            couriers.append({"id": k["id"], "name": k["name"], "store": k["store"], "state": k["state"],
                             "x": round(x, 1), "y": round(y, 1), "order_id": k["order_id"]})
        orders = [{"id": o["id"], "customer_id": o["customer_id"], "name": o["name"], "store": o["store"],
                   "state": o["state"], "dest": o["dest"], "courier": o["courier"],
                   "eta_min": round(self.eta(o), 1), "placed": self.clock_text(o["placed_at"]),
                   "path": o["path"] if o["state"] == "on_the_way" else []}
                  for o in self.orders.values()]
        busy = sum(k["state"] != "idle" for k in self.couriers)
        done = self.counters["delivered"]
        return {"clock": self.clock_text(), "day": self.day_text(), "speed": self.speed, "seq": self.seq,
                "couriers": couriers, "orders": orders,
                "counters": {**self.counters,
                             "in_delivery": sum(o["state"] == "on_the_way" for o in self.orders.values()),
                             "waiting": sum(o["state"] in ("preparing", "waiting") for o in self.orders.values()),
                             "couriers_busy": busy, "couriers_total": len(self.couriers),
                             "late_pct": round(100 * self.counters["late"] / done, 1) if done else 0.0,
                             "avg_delivery_min": round(sum(self.durations) / len(self.durations), 1)
                             if self.durations else None}}

    def order_info(self, order_id):
        """Where a live order is: what a route service needs to compute an ETA (CONTRACTS.md, world API)."""
        o = self.orders.get(order_id)
        if o is None:
            return None
        k = next((c for c in self.couriers if c["id"] == o["courier"]), None)
        at_node = self.stores[o["store"]]["node"]
        next_node = None
        if o["state"] == "on_the_way" and k:
            _, _, at_node = self.position(k)
            i = k["path"].index(at_node)
            next_node = k["path"][i + 1] if i + 1 < len(k["path"]) else None
        elif o["state"] == "delivered":
            at_node = o["dest"]
        return {"order_id": o["id"], "customer_id": o["customer_id"], "store_id": o["store"],
                "state": o["state"], "courier_id": o["courier"], "courier_node": at_node, "next_node": next_node,
                "dest_node": o["dest"], "placed_at": self.clock_text(o["placed_at"]),
                "promised_by": self.clock_text(o["placed_at"] + PROMISED_MIN),
                "sim_eta_min": round(self.eta(o), 1), "items": o["items"], "total_eur": o["total_eur"]}

    def active_order_of(self, customer_id):
        live = [o for o in self.orders.values() if o["customer_id"] == customer_id]
        return max(live, key=lambda o: o["placed_at"]) if live else None

    def events_since(self, since=0, limit=100):
        return [e for e in self.events if e["seq"] > since][-limit:]

    def notes_since(self, customer_id=None, since=0, limit=50):
        return [n for n in self.notes if n["seq"] > since
                and (customer_id is None or n["customer_id"] == customer_id)][-limit:]
