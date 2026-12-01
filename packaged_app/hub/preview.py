"""Preview mode: stand-ins for the services students have not built yet, so the room can show where
the course is going. They are deliberately simple, and labelled "preview" in the page.

  chat(sim, customer_id, message) -> a TEMPLATE answer from the live order (session 5 builds a real LLM)
  search(products, q, k)          -> plain KEYWORD matching (session 6 searches by meaning)
"""
import math
import re
import time

WORD = re.compile(r"[a-z0-9]+")
STOP = {"a", "an", "the", "for", "of", "some", "something", "with", "and", "to", "my", "me", "i", "want", "in"}


def chat(sim, customer_id, message):
    start = time.perf_counter()
    c = sim.customers.get(customer_id)
    if c is None:
        return {"reply": "I don't know this customer.", "tools_used": [], "timings_ms": {"total": 0}}
    o = sim.active_order_of(customer_id)
    m = message.lower()
    hi = f"Hi {c['first_name']}! "
    if any(w in m for w in ("missing", "damaged", "broken", "wrong", "refund")):
        reply = (hi + "Sorry about that. Under our delivery policy a missing or damaged item is refunded "
                 "within 48 hours: tell me which item and I'll open a ticket.")
    elif o is None:
        reply = hi + "I don't see an order on its way right now. Want me to help you with something else?"
    elif o["state"] in ("preparing", "waiting"):
        eta = sim.eta(o)
        reply = (hi + f"Your order {o['id']} ({len(o['items'])} items) is being packed at "
                 f"{sim.stores[o['store']]['name']}. It should be at your door around "
                 f"{sim.clock_text(sim.clock + eta)}, in about {math.ceil(eta)} minutes.")
    elif o["state"] == "on_the_way":
        k = next(x for x in sim.couriers if x["id"] == o["courier"])
        reply = hi + f"{k['name']} is riding to you with order {o['id']}: about {math.ceil(sim.eta(o))} minutes left."
    else:
        reply = hi + f"Your order {o['id']} was delivered at {sim.clock_text(o['delivered_at'])}. Bon appetit!"
    ms = (time.perf_counter() - start) * 1000
    return {"reply": reply, "tools_used": [{"name": "sim.order", "args": {"customer_id": customer_id},
                                            "ms": round(ms, 2)}],
            "timings_ms": {"total": round(ms, 2)}, "model": "template (preview)"}


def words(text):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in WORD.findall(text.lower())} - STOP


def search(products, q, k=8):
    start = time.perf_counter()
    query = words(q)
    scored = []
    for p in products:
        text = words(" ".join([p["name"], p["description"], p["category"], " ".join(p["tags"])]))
        name = words(p["name"])
        hits = len(query & text) + 0.5 * len(query & name)
        if hits:
            scored.append((hits / (1.5 * len(query)), p))
    scored.sort(key=lambda sp: (-sp[0], sp[1]["price_eur"]))
    results = [{"product_id": p["id"], "name": p["name"], "category": p["category"], "price_eur": p["price_eur"],
                "score": round(s, 2), "tags": p["tags"]} for s, p in scored[:k]]
    return {"query": q, "results": results, "method": "keywords (preview)",
            "timings_ms": {"total": round((time.perf_counter() - start) * 1000, 2)}}
