# Architecture (on localhost)

Owner: ........   Group: 3   Modules picked: data pipeline (S2), services (S3), resilience (S4)

This page is for someone who has never seen the project. Read it top to bottom: first what the product does,
then the boxes and how they talk, then each box in detail. Every name in `code font` is a file, a table, a route
or a container you can open in the repository.

---

## 1. The product in two sentences

- Every evening, the managers of Popote's three dark stores (S1, S2, S3) get the quantity of **fresh products**
  (bread, fruit & veg, dairy) to order for tomorrow, chosen to cost the least between what will be **thrown away**
  and what will be **missing**.
- The order **always leaves at 20:00**: the model's order if the 18:30 pipeline produced a valid one, otherwise a
  simple **fallback** order, with an alert to the manager saying why.

What no single course module does alone: the forecast (S1/S2) is useless if it is late, and a service with a
deadline (S3) is useless without a forecast; the resilience patterns (S4) are what make "always at 20:00" true.

### Words used on this page

| Word | Meaning here |
| --- | --- |
| **Dark store** | A small warehouse that only serves delivery orders. Popote has three: S1, S2, S3. |
| **Business day** | The evening when the pipeline runs and the order is sent. The order is for the **next** day (the delivery day). The course data ends on Thu 5 Nov 2026, so our business day is fixed at **Fri 6 Nov** and the delivery day at **Sat 7 Nov**. |
| **Model order** | The quantity computed by the pipeline: the demand **quantile** of the last 8 same weekdays, at the **newsvendor** ratio Cu / (Cu + Co) (Cu = cost of one missing unit, Co = cost of one thrown unit). |
| **Fallback order** | The simple rule used when the model order is not there: the average of the same weekday over the last 4 weeks, rounded up. Computed from Postgres alone. |
| **DAG** | The pipeline's list of steps, each starting only if the previous one succeeded (a "directed acyclic graph"). |
| **Lake** | A bucket of files (here MinIO, one Parquet file per day of sales) that the pipeline reads instead of hammering the database. |
| **Outbox** | A table where the order's message is written in the **same transaction** as the order itself, so a message can never be lost between "order saved" and "message sent". |
| **Idempotency key** | `store + day` (e.g. `S1:2026-11-07`): the same order published or received twice is only sent once. |

---

## 2. The functional view (what happens, no technology)

| When | Step | Who starts it | Data it needs | How fresh |
| --- | --- | --- | --- | --- |
| all day | Customers place orders; "missing item" tickets are recorded | customers | — | live |
| **18:30** | Check yesterday's sales (are they all there? plausible?) | the pipeline | sales up to yesterday | yesterday (today's sales are not complete at 18:30) |
| 18:30 | Forecast tomorrow's demand per store × category, compute the quantity to order | the pipeline | the last 8 same weekdays, costs per category | same evening |
| 18:30 – 19:59 | The manager looks at the suggestion and can correct a quantity | the store manager | the suggested order | live |
| **20:00** | Send the order to the supplier: the model's if it is ready, otherwise the fallback; tell the manager | the 20:00 deadline (restock) | the suggested or fallback order, the corrections | live |
| any time | Compare model vs fallback: € thrown away, missing units, total cost; health of the evening | whoever opens the dashboard | sales, stock, published orders, pipeline runs | refreshed every few seconds |

**Our promise (SLO):** 100 % of orders in the supplier's queue within 5 s after 20:00, every evening. Measured:
0.35 to 1.51 s ([`OPERATIONS.md`](OPERATIONS.md)).

---

## 3. The system view (high level)

One box per container, one arrow per call. Solid arrows are calls the evening depends on; dotted arrows are only
read for display.

```mermaid
flowchart LR
    subgraph public["Published on 127.0.0.1 (the only two doors)"]
        R["restock :8060<br/>service<br/>manager screen + API<br/>20:00 deadline + outbox relay"]
        H["hub :8000<br/>service<br/>the dashboard"]
    end
    subgraph private["Private: compose network only"]
        G["generator<br/>job, runs once"]
        DB[("Postgres<br/>store: the truth")]
        P["pipeline<br/>job: the 18:30 DAG"]
        L[("MinIO 'lake'<br/>bucket: Parquet per day")]
        Q[["Redis queue<br/>list q:orders"]]
        N["notify<br/>service<br/>supplier + managers"]
    end
    Manager(["Store manager"]) -->|"HTTP: see, correct"| R
    Ops(["Team / professor"]) -->|"HTTP"| H
    G -->|"SQL COPY: order lines, stock"| DB
    P -->|"SQL read: sales"| DB
    P -->|"S3 API: write, then read Parquet"| L
    P -->|"SQL write: suggested_orders 'ready', pipeline_runs"| DB
    R -->|"SQL: read order, write published_orders + outbox"| DB
    R -->|"relay: LPUSH order"| Q
    N -->|"BRPOP: pull order"| Q
    R -.->|"HTTP GET /notifications"| N
    H -.->|"HTTP GET /dashboard, /health, /metrics"| R
    H -.->|"HTTP GET /health, /metrics"| N
```

Shapes from the course: **job** = generator, pipeline · **store** = Postgres · **bucket** = lake · **queue** =
outbox + Redis · **service** = restock, notify, hub. There is **no cache** (nothing is read in a tight loop) and **no
load balancer** (one copy of each service is enough for three managers; see section 5).

A version of this drawing for the slides (Excalidraw + PNG) is still to be made from this diagram.

---

## 4. One evening, step by step (the low-level view in time)

This is the path the drills test. Read it as a story.

```mermaid
sequenceDiagram
    autonumber
    participant P as pipeline (18:30)
    participant DB as Postgres
    participant L as lake (MinIO)
    participant M as manager
    participant R as restock
    participant Q as queue (Redis)
    participant N as notify
    P->>DB: start run: new row in pipeline_runs, withdraw old 'ready' orders for tomorrow
    P->>DB: read sales (order_lines + daily_stock)
    P->>L: write the missing days, rewrite yesterday (Parquet)
    P->>L: read yesterday + the last 8 same weekdays
    Note over P: data tests (freshness, volume, values): a failure STOPS the run
    Note over P: forecast + newsvendor, then sanity test (> 3 x usual = STOP)
    P->>DB: write suggested_orders (status 'ready'), run = success
    M->>R: GET / (screen), POST /corrections (until the order leaves)
    R->>DB: store each correction
    Note over R: 20:00:00 — the deadline thread fires (checks the clock every second)
    R->>DB: ONE transaction per store: published_orders (key store+day) + outbox row
    Note over R: no 'ready' order? -> the fallback, with the reason
    R->>Q: relay (every 0.5 s): LPUSH the outbox row, then mark it sent
    N->>Q: BRPOP: take the order
    Note over N: key already seen? ignore it (never twice)
    N-->>N: SUPPLIER line in the log + message to the manager (ALERT if fallback)
    M->>R: GET /messages (the screen shows notify's messages)
```

What can go wrong, and what happens then:

| If… | …then | Seen by the manager as |
| --- | --- | --- |
| the pipeline is still running at 20:00 | no `ready` order → fallback; the late run's order is never sent (the day's order already left) | ALERT "Fallback order sent… the pipeline (run N) was still running at the deadline" |
| yesterday's sales are missing or absurd | the data tests stop the run → fallback | ALERT "…stopped at 'tests': yesterday's sales (…) did not arrive for store(s) …" |
| the lake (MinIO) is down | the pipeline retries 3 times with backoff, then stops → fallback (the fallback does not need the lake) | ALERT "…the database or the lake (MinIO) did not answer after 3 attempts" |
| the queue is down at 20:00 | the order waits in the `outbox`; the relay retries every 0.5 s | the normal message, a little later (3.8 s after the queue came back in our drill) |
| notify is down | orders wait in the queue (append-only file on a volume) | the message when notify is back |
| **Postgres is down** | **nothing works, not even the fallback** (it is computed from Postgres) | no screen, no order. Our weakest point, not drilled. |

---

## 5. The detailed architecture (low level)

### The eight containers

All started by one command (`cd packaged_app && docker compose up -d --build --wait`), defined in
[`packaged_app/docker-compose.yml`](../packaged_app/docker-compose.yml).

| Container | Kind | Where it comes from | Port | Public? | What it keeps | Survives `down`? | Survives `down -v`? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `db` | store | course lab 7 (pgvector Postgres 16 image) | 5432 inside | private | every table, on volume `db_data` | yes | no (rebuilt from the course SQL + the generator) |
| `minio` | bucket | course lab 7 (chainguard MinIO image) | 9000 inside | private | bucket `lake`: `sales/day=YYYY-MM-DD.parquet`, 365 files, 4.4 MB, on volume `bucket_data` | yes | no (the pipeline refills it on its first run: 3.6 s) |
| `generator` | job | ours | — | private | nothing (writes into Postgres, then exits) | — | — |
| `pipeline` | job (a loop that runs the DAG at start and at 18:30) | ours | — | private | nothing (state is in Postgres and the lake) | — | — |
| `restock` | service | ours | **127.0.0.1:8060** | **public** (manager screen + API) | nothing in memory that matters | — | — |
| `queue` | queue | course lab 7 (Redis 7.4, `noeviction`, append-only file) | 6379 inside | private | list `q:orders`, on volume `queue-data` | yes | no |
| `notify` | service | course lab 7 (same base and contract) | 8003 inside | private | managers' messages **in memory** (lost on restart; the orders stay in Postgres) and the set of keys already handled (`orders:seen`, in Redis) | messages: no | no |
| `hub` | service | course lab 7 Control Room, with our Restock panel | **127.0.0.1:8000** | **public** (dashboard) | nothing | — | — |

Start order (enforced by `depends_on`): `db` healthy → `generator` finishes successfully → `pipeline`, `restock`
(also waits for `queue`) → `hub` (waits for `restock` healthy). `--wait` returns when every healthcheck passes:
about 20–25 s once the images are built.

### The orchestrator: the 18:30 DAG

[`packaged_app/pipeline/dag.py`](../packaged_app/pipeline/dag.py). Each step starts only if the previous one
succeeded. One run = one row in `pipeline_runs` (status, failed step, message in plain words, duration).

| # | Step | Reads | Writes | Stops the run when |
| --- | --- | --- | --- | --- |
| 0 | start | — | `pipeline_runs` (new row); **deletes** tomorrow's `ready` orders, so only this run can make them ready again | Postgres does not answer |
| 1 | ingest | `order_lines` + `daily_stock` (Postgres) | the lake: every missing day, and always yesterday again (late data) | Postgres or the lake does not answer after 3 attempts |
| 2 | data tests | yesterday + the same weekday of the last 4 weeks (lake) | — | **freshness**: 0 order lines yesterday for a store · **volume**: units sold outside 0.3–3 × the usual · **values**: null or negative quantity, unknown store or category ([`data_tests.py`](../packaged_app/pipeline/data_tests.py)) |
| 3 | forecast + newsvendor | the last 8 same weekdays (lake), mean catalogue price per category (`world/data/products.json`), margin and penalty ([`generator/config.yaml`](../packaged_app/generator/config.yaml)) | — | fewer than 8 weeks of history |
| 4 | sanity | the quantities just computed | — | one quantity above 3 × the usual (stops the **whole** run: the 3 stores get the fallback) |
| 5 | write | — | `suggested_orders` for tomorrow, status `ready`, in one transaction | Postgres does not answer |

- **Retries:** infrastructure errors (database, lake) are retried twice with backoff (2 s, then 4 s). A failed data
  test is **never** retried: the data will not fix itself in 4 seconds.
- **Schedule:** the container runs the DAG once at start (so the demo has orders ready), then every day at `RUN_AT`
  (18:30, Paris time). Manual run: `docker compose exec pipeline python dag.py`.
- **Measured:** 0.18 s median per run once the lake is full, 3.6 s for the first run (fills 365 days).

### The 20:00 deadline and the outbox

[`packaged_app/restock/app.py`](../packaged_app/restock/app.py) runs two background threads next to its API:

1. **The deadline** checks the clock every second. At `PUBLISH_AT` (20:00, Paris time) it publishes tomorrow's
   order for each store. For each store, **one transaction** writes the order in `published_orders` (primary key
   `store_id, day`: a second publish finds the row and sends nothing) and its message in `outbox`.
2. **The relay** reads the unsent `outbox` rows every 0.5 s (`FOR UPDATE SKIP LOCKED`), pushes each one to the
   Redis list `q:orders`, then marks it `sent_at`. If Redis is down, the rows simply wait.

notify then takes each message off the queue (`BRPOP`) and adds its key to the Redis set `orders:seen`; a key
already in the set is ignored. Result: **never lost** (outbox), **never twice** (two keys: `published_orders` on
the way out, `orders:seen` on the way in).

### Where each piece of data lives

| Data | Where | Written by | Read by |
| --- | --- | --- | --- |
| Customers, orders, tickets (course data) | Postgres `customers`, `orders`, `tickets` (from `world/db/`) | Postgres init, once | generator, restock (`/dashboard`) |
| Fresh products inside each order | Postgres `order_lines` | generator | pipeline, restock (fallback, dashboard) |
| Stock per store × day × category (delivered, sold, thrown, missing, expiry) | Postgres `daily_stock` | generator | pipeline, restock |
| Sales history for the forecast | lake (MinIO bucket `lake`, one Parquet file per day) | pipeline (ingest) | pipeline (tests, forecast) |
| Pipeline runs | Postgres `pipeline_runs` | pipeline | restock (screen, dashboard) |
| Tomorrow's model order | Postgres `suggested_orders` (status `ready`) | pipeline | restock |
| Manager corrections (all kept) | Postgres `corrections` | restock (`POST /corrections`) | restock (the latest one per line is applied) |
| The order that left | Postgres `published_orders` | restock (20:00) | restock, dashboard |
| The message to send | Postgres `outbox`, then Redis `q:orders` | restock, relay | relay, notify |
| Keys already handled | Redis set `orders:seen` | notify | notify |
| Messages to the managers | notify's memory (last 5,000) | notify | restock (`GET /messages`), hub |
| Costs and assumptions (waste rates, margin 40 %, penalty 0.50 €) | `packaged_app/generator/config.yaml` = `ASSUMPTIONS.md` | us | generator, pipeline, restock |

Nothing important lives only in memory except the managers' messages, which can be rebuilt from
`published_orders`.

### Every arrow: pulled or pushed, lost or doubled

| Arrow | Pushed or pulled | If it is lost | If it arrives twice |
| --- | --- | --- | --- |
| generator → Postgres | pushed, once at start (TRUNCATE + COPY in one transaction) | the transaction rolls back; the container exits 1 and nothing else starts | same seeded data: identical result |
| pipeline ← Postgres, pipeline ↔ lake | pulled by the pipeline at 18:30 | retried twice, then the run stops → fallback | ingest rewrites the same day file: harmless |
| pipeline → `suggested_orders` | pushed, one transaction | no `ready` order → fallback | the run first deletes then rewrites tomorrow's rows: harmless |
| manager → restock (`POST /corrections`) | pushed by the manager | the screen shows an error; the manager clicks again | two correction rows; the latest one wins |
| restock → `published_orders` + `outbox` | pushed at 20:00, one transaction per store | the transaction did not happen: nothing half-sent | primary key `store + day`: the second publish answers `already_published` |
| outbox → queue (relay) | pushed every 0.5 s | the row stays unsent and is retried | possible (crash between push and mark): notify ignores the second copy |
| queue → notify | pulled (`BRPOP`) | **weak spot:** notify takes the message off the queue *before* handling it; a crash in between loses the supplier line (the order stays in `published_orders` and `outbox`, it can be replayed by hand) | key already in `orders:seen`: ignored |
| restock → notify (`GET /notifications`) | pulled by the screen every 5 s | the screen shows "notify unreachable"; nothing else is affected | read-only |
| hub → restock, notify | pulled every 3 s | the dashboard goes stale; nothing else is affected | read-only |

### Public and private

- **Two published ports, both on 127.0.0.1 only** (not reachable from another machine): `8060` (restock: the
  manager screen and the API, `/docs` for the list of routes) and `8000` (hub: the dashboard).
- Everything else is reached **by name on the compose network** (`db`, `minio`, `queue`, `notify`) and has no
  published port.
- There is **no login** on the two public ports: anyone on the laptop can correct an order or trigger the
  deadline. In the cloud they go behind a login ([`CLOUD.md`](CLOUD.md)).
- Passwords are demo values set in the compose file (`popote-local-only`), overridable by environment variables;
  no `.env` file is committed.

### No load balancer, one copy of each service

Three managers open one screen each, mostly in one evening hour; the API answers in 11 ms (p50) and 24 ms (p95).
One copy of each service is plenty. If restock ran in several copies, the deadline thread would fire in each copy:
that is harmless (the primary key `store + day` lets only one publish through) but wasteful; the relay already
uses `SKIP LOCKED` so two relays would not send the same row twice.

---

## 6. Box by box

### Generator — `packaged_app/generator/` (job, run once at start)
- **What it does:** completes the course data with what it lacks: the fresh products inside each real order
  (`order_lines`), the stock per store, day and category (`daily_stock`: delivered, sold, thrown, missing), and
  expiry dates. **Seeded** (seed 42): the same data on every run (fingerprints checked). Every invented number is
  in [`ASSUMPTIONS.md`](../ASSUMPTIONS.md) and in `config.yaml`. Course module: S2 (data).
- **Checks after each run** ([`checks.py`](../packaged_app/generator/checks.py)): the lines never exceed each
  order's real total; the bread weekend effect is visible (+29.9 % for +30 % claimed); stock-out days are exactly
  the "missing item" ticket days; waste rates are within 20 % of the sourced ones. A failed check exits 1 and the
  rest of the stack does not start.
- **Calls:** Postgres. **Called by:** nobody (compose starts it).
- **Keeps:** nothing. **When it fails:** nothing else starts (`service_completed_successfully`). In production it
  disappears: the real order system and the warehouse software write these tables.

### Postgres — `db` (store)
- **What it does:** the source of truth. Created at first start from the course's `world/db/01_schema.sql` and
  `02_seed.sql`, then our [`db/03_restock.sql`](../packaged_app/db/03_restock.sql) and
  [`db/04_publish.sql`](../packaged_app/db/04_publish.sql). 30 MB once loaded. Course module: S2.
- **Called by:** generator, pipeline, restock (over SQL, user `popote`). **Calls:** nobody.
- **Keeps:** everything, on volume `db_data`: survives a restart and `docker compose down`, not `down -v`.
- **When down:** no forecast, no fallback, no screen, **no order at 20:00**. The manager sees nothing. This is our
  single point of failure, stated in the README; the first action is to restart it and check the disk.

### Lake — `minio` (bucket)
- **What it does:** keeps the sales history as Parquet files (one per day, 9 rows: 3 stores × 3 categories), so
  the forecast reads weeks of history without loading Postgres. Course module: S2.
- **Called by:** the pipeline only (S3 API, `minio` Python client). **Calls:** nobody.
- **Keeps:** bucket `lake` on volume `bucket_data`. Lost with `down -v`, rebuilt by the next pipeline run.
- **When down:** the pipeline retries, then stops at `ingest` → the fallback leaves at 20:00 with an alert. Back
  to normal 3 s after MinIO restarts (drill "lake down").

### Pipeline — `packaged_app/pipeline/` (job: the 18:30 DAG)
- **What it does:** the six steps of section 5. Course modules: S2 (pipeline, data tests), S1 (classic ML:
  empirical quantile), S4 (retries, stop-not-warn).
- **Calls:** Postgres, the lake. **Called by:** its own clock (18:30) or by hand.
- **Keeps:** nothing; its state is in `pipeline_runs`, `suggested_orders` and the lake.
- **When down or late:** no `ready` order at 20:00 → restock sends the fallback and the manager gets an alert
  with the reason. The order still leaves on time.

### restock — `packaged_app/restock/` (service: the 20:00 deadline)
- **What it does:** the manager screen and the API, the 20:00 deadline, the outbox relay, and the dashboard's data.
  Course modules: S3 (service), S4 (outbox, idempotency).
- **Routes:** `GET /` (screen) · `GET /orders/{store}/{day}` (tomorrow's order: model if ready, else fallback,
  with corrections applied) · `GET /orders/{store}/{day}/why` (read only: the last 8 same weekdays and the costs
  behind each line, for the screen's *Why this number?*) · `POST /corrections` (409 once the order has left) · `POST /publish` (what the
  deadline does, by hand for the demo) · `GET /messages` (the managers' messages, read from notify) ·
  `GET /dashboard` (what the hub shows) · `GET /health`, `/metrics`.
- **Calls:** Postgres (SQL), the queue (relay), notify (`GET /notifications`). **Called by:** the manager's browser,
  the hub.
- **Keeps:** nothing that matters in memory; everything is in Postgres.
- **When down:** the manager cannot see or correct the order, and **nobody sends it at 20:00** while it is down.
  When it restarts the same evening, the deadline thread does not catch up on a missed minute: someone must call
  `POST /publish` (one click on the screen). Docker restarts it automatically (`restart: unless-stopped`).

### Queue — `queue` (Redis, the course's queue block)
- **What it does:** carries the orders from restock to notify, so that notify being slow or down never blocks the
  20:00 deadline. `noeviction`: a full queue refuses new messages instead of dropping old ones. Course module: S4.
- **Called by:** restock's relay (push), notify (pull).
- **Keeps:** the list `q:orders` and the set `orders:seen`, on volume `queue-data` (append-only file).
- **When down:** orders wait in the Postgres `outbox` and leave when it is back (3.8 s after, in our drill).

### notify — `packaged_app/notify/` (service, from the course lab)
- **What it does:** for each order taken from the queue: one `SUPPLIER <- order …` line in its log (in production:
  the supplier's EDI or e-mail) and a message to the store's manager (`manager-S1`…), an **ALERT** when the fallback
  was sent, with the reason. Course module: S3.
- **Routes:** `GET /notifications` (polling), `GET /stream` (server-sent events), `POST /notify`, `GET /health`,
  `/metrics`. Private: only restock and the hub call it.
- **Keeps:** the messages in memory (lost on restart), the handled keys in Redis.
- **When down:** orders wait in the queue; the managers' messages arrive when it is back.

### Dashboard — `hub` (the course's Control Room, with our Restock panel)
- **What it does:** shows, from restock's `GET /dashboard`: model vs fallback over the last 8 weeks (total cost,
  € thrown away, missing units per 100 orders), the share of fallback orders sent, the last pipeline runs, tonight's
  order per store; and the System panel with every service's health. Our panel:
  [`hub/static/js/restock.js`](../packaged_app/hub/static/js/restock.js). Course module: S3.
- **Calls:** restock and notify through its forwarder `/api/svc/<name>/…` (the page never calls a service
  directly). **Called by:** your browser.
- **When down:** nothing breaks; we lose visibility. The order still leaves at 20:00.

---

## 7. How to start it

```bash
cd packaged_app
docker compose up -d --build --wait     # all eight boxes; returns when every healthcheck passes
```

Then open **http://localhost:8000** (dashboard) and **http://localhost:8060** (manager screen). The first start
takes about 1 min 40 s (build 70 s + start 29 s, measured on a fresh clone on 1 Dec 2026). `docker compose down -v`
removes everything (containers, network, the three named volumes).

Three things to try, the timed drills (`./drills.sh late | missing-sales | lake-down`) and the full list of
known limits are in [`packaged_app/README.md`](../packaged_app/README.md). The ones that matter for the
architecture:

- **Postgres down = no order at all**, not even the fallback. Not drilled.
- **notify takes a message off the queue before handling it:** a crash in between loses the supplier line.
- **The business day is fixed** (6 Nov → orders for 7 Nov), because the course data stops on 5 Nov. Once that order
  has left, later evenings send nothing new; the demo uses the manual triggers.
- **No login** on the two public ports.
- **The sanity test stops the whole run**, so one absurd number sends the fallback to all three stores.

## 8. Where to look in the code

| You want to understand… | Open |
| --- | --- |
| how the data is generated | `packaged_app/generator/generate.py`, `config.yaml`, `checks.py` |
| the 18:30 DAG and its tests | `packaged_app/pipeline/dag.py`, `data_tests.py` |
| the model and the fallback | `packaged_app/pipeline/newsvendor.py`, `fallback.py` (restock uses the same two files) |
| the 20:00 deadline, outbox, relay, API | `packaged_app/restock/app.py` |
| the manager screen | `packaged_app/restock/static/index.html` |
| the supplier and manager messages | `packaged_app/notify/app.py` |
| the dashboard panel | `packaged_app/hub/static/js/restock.js` |
| the tables | `packaged_app/db/03_restock.sql`, `04_publish.sql` |
| the main number (model vs fallback) | `analysis/backtest.py` → `docs/backtest.md` |
| the timed drills | `packaged_app/drills.sh` → `docs/OPERATIONS.md` |
