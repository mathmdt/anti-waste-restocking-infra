"""Make Popote's customers (with a year of order history) and its couriers.

Run:   python world/make_customers.py   (after make_city.py)  -> world/data/customers.json, couriers.json

Seeded, pure Python. Each customer is simulated day by day over the last 12 months:
  - they order at their own rhythm (some twice a week, some once a month), more on weekends;
  - each delivery takes prep + ride (far from the store = longer) + rush hour + rain + rare incidents;
    Popote promises 30 minutes, so some deliveries are late;
  - a late delivery can end in a complaint (a support ticket);
  - after each order a customer may LEAVE (stop ordering): more likely after a late delivery, a
    complaint, or when they live far from the store. A few come back months later.
That is the hidden truth the churn model of world/train_churn.py has to find from the history.

Two customers are written by hand, for the labs:
  C-0007 Karim Haddad  loyal, orders every few days, rarely late
  C-0042 Ines Moreau   ordered a lot, then a 28-minute-late delivery and a complaint on 22 Sep,
                       nothing since: "at risk". The stale-profile experiment of lab 1 uses her.
"""
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 2026
N_CUSTOMERS = 2000
TODAY = date(2026, 11, 6)        # the world's "today" (lab 1 day). History stops the day before.
HISTORY_DAYS = 365
PROMISED_MIN = 30
DATA = Path(__file__).parent / "data"

FIRST = ["Ines", "Karim", "Lea", "Mamadou", "Chloe", "Yanis", "Camille", "Hugo", "Sarah", "Lucas", "Amina",
         "Thomas", "Manon", "Nathan", "Fatou", "Louis", "Zoe", "Mehdi", "Jade", "Theo", "Lina", "Adam",
         "Emma", "Rayan", "Alice", "Gabriel", "Nour", "Arthur", "Clara", "Moussa", "Juliette", "Samir",
         "Louise", "Ibrahim", "Anais", "Paul", "Yasmine", "Victor", "Ana", "Enzo", "Maeva", "Jules",
         "Sofia", "Ilyes", "Margaux", "Leo", "Aicha", "Raphael", "Eva", "Bilal", "Romane", "Noah",
         "Mei", "Antoine", "Priya", "Maxime", "Awa", "Quentin", "Elif", "Baptiste"]
LAST = ["Martin", "Bernard", "Haddad", "Moreau", "Diallo", "Petit", "Nguyen", "Lefebvre", "Benali",
        "Laurent", "Garcia", "Traore", "Roux", "Fontaine", "Mercier", "Chevalier", "Kone", "Dubois",
        "Lambert", "Bonnet", "Rousseau", "Meyer", "Lopez", "Faure", "Andre", "Girard", "Ndiaye",
        "Morel", "Mansouri", "Dupont", "Gauthier", "Perrin", "Robin", "Masson", "Sanchez", "Henry",
        "Cohen", "Barbier", "Boyer", "Leroy", "Da Silva", "Rey", "Chen", "Aubert", "Colin", "Vidal",
        "Benoit", "Ferreira", "Caron", "Schmitt"]
COURIER_NAMES = ["Yanis", "Moussa", "Lea", "Sofiane", "Clara", "Kevin", "Aya", "Mathis", "Nadia", "Ousmane",
                 "Lou", "Bastien", "Imane", "Dylan", "Sami", "Jeanne", "Malik", "Elsa", "Ryan", "Lila",
                 "Adrien", "Kenza", "Marius", "Selma", "Axel", "Noemie", "Idriss", "Pauline", "Tom", "Hana"]
VEHICLES = {"e-bike": 1.0, "bike": 0.9, "e-scooter": 1.1}   # speed factor on the road times
# When people order (hour of day -> weight): a lunch bump and a big dinner peak.
HOURS = {8: 2, 9: 3, 10: 3, 11: 5, 12: 9, 13: 8, 14: 4, 15: 3, 16: 4, 17: 7, 18: 11, 19: 15,
         20: 14, 21: 9, 22: 5, 23: 2}
OTHER_REASONS = ["missing item", "damaged item", "wrong item"]


def nearest_store(trees, node):
    return min(trees, key=lambda s: trees[s]["dist"][node])


def delivery(rng, usual_min, hour, rainy):
    """How many minutes this delivery takes: prep + ride + rush + rain + rare incidents."""
    m = rng.uniform(5, 12) + usual_min * rng.uniform(1.0, 1.6)
    if 18 <= hour <= 21:
        m += rng.uniform(0, 10)
    if rainy:
        m += rng.uniform(5, 18)
    if rng.random() < 0.06:
        m += rng.uniform(10, 35)
    return round(m)


class Counter:
    def __init__(self):
        self.orders = 0
        self.tickets = 0

    def order_id(self):
        self.orders += 1
        return f"O-{self.orders:06d}"

    def ticket_id(self):
        self.tickets += 1
        return f"T-{self.tickets:05d}"


def one_order(rng, ids, c, day, rainy, hour=None, late_by=None):
    """One order and maybe one complaint. Returns (order row, ticket row or None, minutes late)."""
    hour = hour if hour is not None else rng.choices(list(HOURS), weights=list(HOURS.values()))[0]
    placed = f"{day.isoformat()}T{hour:02d}:{rng.randrange(60):02d}"
    total = round(math.exp(rng.gauss(c["basket_mu"], 0.35)), 2)
    items = max(1, round(total / 4.5 + rng.gauss(0, 1)))
    took = PROMISED_MIN + late_by if late_by is not None else delivery(rng, c["delivery_min"], hour, rainy)
    late = took - PROMISED_MIN
    oid = ids.order_id()
    ticket = None
    p_complaint = 0.015 + (0.35 if late > 15 else 0.12 if late > 5 else 0)
    if late_by is not None or rng.random() < p_complaint:
        reason = "late delivery" if late > 5 else rng.choice(OTHER_REASONS)
        ticket = [ids.ticket_id(), oid, day.isoformat(), reason]
    return [oid, placed, total, items, PROMISED_MIN, took], ticket, late


def simulate(rng, ids, c, rain_days, end=TODAY, stay_until=None):
    """Day by day from the start of the history (or signup) to the day before `end`.
    stay_until: the customer cannot leave before that day (for the hand-written customers)."""
    start = max(date.fromisoformat(c["signup"]), TODAY - timedelta(days=HISTORY_DAYS))
    active, comeback = True, None
    day = start
    while day < end:
        if not active and comeback and day >= comeback:
            active, comeback = True, None
        if active:
            weekend = 1.35 if day.weekday() >= 4 else 0.85
            if rng.random() < c["rate"] / 30 * weekend:
                order, ticket, late = one_order(rng, ids, c, day, day in rain_days)
                c["orders"].append(order)
                if ticket:
                    c["tickets"].append(ticket)
                hazard = (0.015 + 0.004 * max(0, late) + (0.12 if ticket else 0)
                          + 0.003 * max(0, c["delivery_min"] - 12)) * math.exp(-0.5 * c["patience"])
                leaving = rng.random() < hazard
            else:
                leaving = rng.random() < 0.001   # people also just drift away
            if leaving and (stay_until is None or day >= stay_until):
                active = False
                comeback = day + timedelta(days=rng.randint(40, 200)) if rng.random() < 0.2 else None
        day += timedelta(days=1)


def signup_date(rng):
    r = rng.random()
    if r < 0.65:
        lo, hi = date(2023, 3, 1), TODAY - timedelta(days=HISTORY_DAYS)
    elif r < 0.95:
        lo, hi = TODAY - timedelta(days=HISTORY_DAYS), TODAY - timedelta(days=30)
    else:
        lo, hi = TODAY - timedelta(days=30), TODAY - timedelta(days=1)
    return (lo + timedelta(days=rng.randrange((hi - lo).days))).isoformat()


def main():
    rng = random.Random(SEED)
    city = json.loads((DATA / "city.json").read_text())
    trees = json.loads((DATA / "sim_routes.json").read_text())["trees"]
    nodes, districts = city["nodes"], [d["name"] for d in city["districts"]]
    # More people live in the centre than near the ring road.
    weights = [math.exp(-1.3 * (((x - 500) / 470) ** 2 + ((y - 350) / 320) ** 2)) for x, y, _ in nodes]
    rain_days = {TODAY - timedelta(days=d) for d in rng.sample(range(1, HISTORY_DAYS), 40)}
    ids = Counter()

    def new_customer(n, first, last, node, signup, rate, patience):
        store = nearest_store(trees, node)
        return {"id": f"C-{n:04d}", "first_name": first, "last_name": last,
                "district": districts[nodes[node][2]], "home_node": node, "store": store,
                "delivery_min": round(trees[store]["dist"][node], 1), "signup": signup,
                "rate": rate, "patience": patience, "basket_mu": rng.gauss(3.45, 0.25),
                "orders": [], "tickets": []}

    def node_in(district):
        return rng.choice([i for i, n in enumerate(nodes) if districts[n[2]] == district])

    customers = []
    for n in range(1, N_CUSTOMERS + 1):
        if n == 7:   # Karim: loyal, close to the store, patient
            c = new_customer(n, "Karim", "Haddad", node_in("Belleville"), "2023-09-14", 10, 2.0)
            simulate(rng, ids, c, rain_days, stay_until=TODAY)
        elif n == 42:  # Ines: a good customer until a late delivery and a complaint on 22 Sep
            c = new_customer(n, "Ines", "Moreau", node_in("Marais"), "2024-03-12", 6, 1.0)
            last_day = date(2026, 9, 22)
            simulate(rng, ids, c, rain_days, end=last_day, stay_until=last_day)
            order, ticket, _ = one_order(rng, ids, c, last_day, True, hour=19, late_by=28)
            c["orders"].append(order)
            c["tickets"].append(ticket)
        else:
            node = rng.choices(range(len(nodes)), weights=weights)[0]
            c = new_customer(n, rng.choice(FIRST), rng.choice(LAST), node, signup_date(rng),
                             min(20, max(0.3, math.exp(rng.gauss(0.8, 0.7)))), rng.gauss(0, 1))
            simulate(rng, ids, c, rain_days)
        customers.append(c)

    out = []
    for c in customers:
        c["orders"].sort(key=lambda o: o[1])
        out.append({k: c[k] for k in ("id", "first_name", "last_name", "district", "home_node", "store",
                                       "delivery_min", "signup", "orders", "tickets")})
    (DATA / "customers.json").write_text(json.dumps(
        {"about": "synthetic customers of Popote, made by make_customers.py. orders: [order id, placed at, "
                  "total EUR, items, promised minutes, delivered after minutes]; tickets: [ticket id, order id, "
                  "opened on, reason]",
         "today": TODAY.isoformat(), "promised_min": PROMISED_MIN, "customers": out},
        ensure_ascii=False, separators=(",", ":")))

    couriers = []
    for i, name in enumerate(COURIER_NAMES):
        vehicle = rng.choice(list(VEHICLES))
        couriers.append({"id": f"K-{i + 1:02d}", "name": name, "store": f"S{i % 3 + 1}", "vehicle": vehicle,
                         "speed": round(VEHICLES[vehicle] * rng.uniform(0.92, 1.08), 2)})
    (DATA / "couriers.json").write_text(json.dumps({"couriers": couriers}, indent=1))

    n_orders = sum(len(c["orders"]) for c in out)
    late = sum(o[5] - o[4] > 10 for c in out for o in c["orders"])
    print(f"customers.json: {len(out)} customers, {n_orders} orders ({100 * late / n_orders:.1f}% more than "
          f"10 min late), {sum(len(c['tickets']) for c in out)} tickets")
    print(f"couriers.json: {len(couriers)} couriers")



if __name__ == "__main__":
    main()
