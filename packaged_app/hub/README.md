# hub: the dashboard (the course's Control Room, lab 7)

The course's hub, copied from lab 7 with as few changes as possible:

| What | Change |
| --- | --- |
| `services.json` | lists our services: `restock` (panel Restock) and `notify` (System panel) |
| `static/js/restock.js` | **new**: the Restock panel, reads `GET /api/svc/restock/dashboard` (forwarded to restock) |
| `static/js/core.js` | declares the `restock` panel and its icon |
| `static/index.html`, `room.css` | only the Restock and System panels; the city's header counters are hidden |
| `app.py` | works without an `orders` service (`NO_ORDERS`); everything else unchanged |
| removed | the city panels' scripts (map, customers, phone, orders, chat, search, cloud, traffic) and `load_test.py` |

The hub still runs the course's city simulation (`/world/sim.py`, mounted read-only): `app.py` needs it at start.
Every 2 s it asks each service `GET /health` and `GET /metrics` (System panel); the page never calls a service
directly, it goes through `/api/svc/<name>/...`.
