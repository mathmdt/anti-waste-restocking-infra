# platform/hub: the Popote Control Room

One FastAPI app that serves one page (plain HTML, CSS and JavaScript, SVG for the drawings, nothing
from the internet), runs the simulated city (`../world/sim.py`) and forwards the page's calls to
the students' services.

| File | What |
| --- | --- |
| `app.py` | the routes: page, `/api/config`, `/api/status`, `/api/svc/<name>/...` (forwarding), world and sim API, previews |
| `registry.py` | which services exist (`services.json` + the `*_URL` variables) and the poller (`/health`, `/metrics` every 2 s, 3 minutes of history) |
| `traffic.py` | fake order traffic for stress tests: Poisson arrivals, surges, counters (`GET`/`POST /traffic`, CONTRACTS.md section 10) |
| `preview.py` | stand-ins for the Preview switch: a template chatbot and a keyword search |
| `services.json` | the course's services: name, session, panel, variable |
| `static/index.html`, `static/room.css` | the page and its look (course palette: navy, light blue, coral, cyan, Arial) |
| `static/js/core.js` | polling, panel states (live, preview, not built yet, down, waiting), header |
| `static/js/<panel>.js` | one file per panel: `map`, `customers`, `system`, `phone`, `orders`, `chat`, `search`, `cloud`, `traffic` |

## Adding a service in a lab

1. Build it to its contract (`CONTRACTS.md`), with `/health` and `/metrics`.
2. In the lab's `docker-compose.yml`, add the service and set its variable on the hub
   (`ROUTE_URL: http://route:8002`). The panel lights up as soon as `/health` answers.
3. Something that is not in `services.json` (a warmer, a bucket...): `HUB_EXTRA_SERVICES=warmer=http://warmer:8007`
   gives it a row in the System panel.

The hub image copies its code; compose mounts `./world` at `/world`. Variables: `CHURN_URL`,
`ROUTE_URL`, `NOTIFY_URL`, `ORDERS_URL`, `TALK_URL`, `FIND_URL`, `LEGACY_URL`, `HUB_EXTRA_SERVICES`,
`SIM_SPEED` (default 15), `LAB`. Add `?preview` to the URL to open the room with Preview on.

## Fake order traffic

Off by default. The Traffic panel (or `POST /traffic`) turns it on: random orders at a chosen rate,
surges of x5 or x20 for 60 s, sent to `ORDERS_URL` like the city's orders, ids `T-...`. Measured on a
laptop with lab 7's compose (hub, orders, 2 workers, route, notify): x20 on 600 a minute, so about 200
orders a second for 60 s, 11,864 made, 0 failed, POST p95 28 ms seen from the hub, the room's
`/api/status` answering in 2 to 6 ms; the 2 workers dispatch about 4 a second, so the queue grew to 12,800.
