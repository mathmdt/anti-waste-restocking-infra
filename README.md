# Anti-waste restocking — Group 3

Mathilde Maudet · Santiago Pastrana · Lucas Duthu Paloumet · Emma Neumayer · Laura Oldakowski
Advanced Cloud AI Infrastructure, Albert School — oral on Fri 4 Dec 2026.

**In one sentence:** every evening, each of Popote's three dark stores receives the quantity of fresh products
(bread, fruit and vegetables, dairy) to order for tomorrow, chosen to cost the least between what is thrown away
and what is missing — and the order always leaves at **20:00**, even when part of the system fails.

---

## 1. Why this product

| | |
| --- | --- |
| **Who has the problem** | The managers of the 3 dark stores, who order fresh products every evening by gut feeling. |
| **What it costs** | Too much ordered → products thrown away (about **4.8 %** of fresh sales, see [`ASSUMPTIONS.md`](ASSUMPTIONS.md)). Too little → "missing item" tickets and customers who leave. |
| **The decision that changes** | How much of each fresh category to order, per store, for tomorrow. |
| **Business metric** | **Total cost of the fresh order** per store per week: € thrown away (at purchase price) + € of stock-outs (lost margin + 0.50 € penalty). Target: below the fallback. Backtest: **−3 %** ([`docs/backtest.md`](docs/backtest.md)). |
| **Guardrails** | Neither part may go up vs the fallback: € thrown away (backtest −2 %) and missing units per 100 orders (backtest −5 %; in production: "missing item" tickets per 100 orders). |
| **Baseline** | The fallback order: average of the same weekday over the last 4 weeks. |

---

## 2. The evening, step by step (functional view, no technology)

| Time | Step | Started by | Data it needs |
| --- | --- | --- | --- |
| all day | Orders and "missing item" tickets are recorded | customers | — |
| **18:30** | Check today's sales, forecast tomorrow's demand, compute the quantity to order | the pipeline | sales history per store × day × category |
| 18:30 – 19:55 | The manager sees the suggestion and can correct a quantity | the manager | suggested order |
| **20:00** | The order goes to the supplier: the forecast if it is ready and valid, **otherwise the fallback** | the restock service | validated or fallback order |
| next day | Measure € thrown away and stock-outs, model vs fallback | the dashboard | sales, stock, expiry |

**The deadline is our SLO:** 100 % of orders sent before 20:00.

---

## 3. The architecture

```mermaid
flowchart LR
    G["Generator (job, seeded)<br/>order lines, stock, expiry"] --> DB[("Postgres<br/>the truth")]
    DB --> P["Pipeline at 18:30 (job / DAG)<br/>data tests → forecast → newsvendor → sanity test"]
    P --> L[("Lake (MinIO)<br/>Parquet history")]
    L --> P
    P -->|"suggested_orders (status = ready)"| DB
    DB --> R["restock (service)<br/>publishes at 20:00, or the fallback"]
    M["Store manager"] -->|"corrects a quantity"| R
    R --> Q[["Outbox + queue<br/>order to send"]]
    Q --> N["notify (service)<br/>supplier + manager"]
    N --> M
    DB --> D["Dashboard (hub)<br/>€ thrown, stock-outs / 100 orders"]
```

Shapes from the course: **job** = generator, pipeline · **store** = Postgres · **bucket** = lake ·
**queue** = outbox + queue · **service** = restock, notify, dashboard. No cache: nothing is read in a loop.

### The components, one by one

#### 1. Generator — `packaged_app/generator/` (job, run once)
- **What:** completes the course data with what it lacks — the fresh products inside each order, the evening
  stock per store, and expiry dates. Starts from the real orders (store, date, total, item count).
- **Rules from the professor:** in the repository, **seeded** (same data every run), assumptions written in
  [`ASSUMPTIONS.md`](ASSUMPTIONS.md).
- **Checks after each run** (`checks.py`): generated lines add up to each order's real total · the weekend
  effect we claim is visible · days with zero stock match days with "missing item" tickets.
- **In production:** replaced by the order system and the warehouse software.

#### 2. Postgres — the store (S2)
- **What:** the source of truth: orders, order lines, tickets, stock, `suggested_orders`, `corrections`, `outbox`.
- **When down:** nothing works; the fallback cannot be computed either. Our weakest point, stated honestly.

#### 3. Lake — MinIO bucket (S2)
- **What:** the sales history as Parquet files, so the forecast reads weeks of data without slowing the database.
- **When down:** the forecast cannot run → the fallback is sent at 20:00.

#### 4. Pipeline at 18:30 — `packaged_app/pipeline/` (job, DAG — S2, S4)
Five steps, each starting only if the previous one succeeded:
1. **Ingest:** copy today's sales from Postgres to the lake.
2. **Data tests (stop, not warn):** today's sales are there (freshness), volume is plausible, no negative or null
   quantities. A failed test stops the forecast → the fallback will be used.
3. **Forecast:** for each store × category × tomorrow's weekday, the demand **quantile** from the last 8 same
   weekdays.
4. **Newsvendor:** order quantity = the demand quantile at the critical ratio
   `Cu / (Cu + Co)` (Cu = cost of one unit missing, Co = cost of one unit thrown away; values in `ASSUMPTIONS.md`).
5. **Sanity test:** a quantity above 3 × the usual is blocked. Then write `suggested_orders` with `status = ready`.

#### 5. restock — `packaged_app/restock/` (service — S3)
- **What:** holds the deadline. API to see and correct tomorrow's order (each correction is logged so the model
  can learn from it). At **20:00** it publishes the `ready` order — or, if there is none, the **fallback**
  (average of the same weekday over the last 4 weeks).
- **Publishing** goes through the **outbox** (order + message in one transaction) and the queue, with the key
  `store + date`: never lost, never sent twice (S4).

#### 6. notify (service — S3)
- **What:** sends the order to the supplier and tells the manager; **alerts** when the fallback was sent.

#### 7. Dashboard — hub (service — S3)
- **What:** € thrown away, stock-outs per 100 orders, share of fallback orders, pipeline status, model vs fallback.

---

## 4. The failure drills (the professor's three)

| Drill | What happens | What we time |
| --- | --- | --- |
| The pipeline is late at 19:55 | At 20:00 restock finds no `ready` order → sends the fallback, notify alerts the manager | Did the order leave at 20:00? |
| Yesterday's sales did not arrive | The freshness test stops the forecast → fallback | Delete yesterday's lines, rerun the DAG |
| The forecast is down | The forecast is a step of the DAG, not a service → same as drill 1 | — |

Results, with numbers measured on our running product, go in [`docs/OPERATIONS.md`](docs/OPERATIONS.md).

---

## 5. Repository layout

```
anti-waste-restocking/
  README.md                 this file: the product and its architecture
  PLAN.md                   business case (one page) + session log
  ASSUMPTIONS.md            every number we invent, with its source (shared with the professor)
  docs/
    BUSINESS.md             the pain in euros, the decision, the KPIs, wrong by half
    ARCHITECTURE.md         functional view, system view, box by box
    DECISIONS.md            our measured numbers, then one entry per decision
    OPERATIONS.md           SLO, what we watch, the drills
    CLOUD.md                provider, what moves, the monthly bill
  packaged_app/             the product, one command
    docker-compose.yml
    README.md               how to start it, three things to try, what does not work
    drills.sh               the three failure drills, timed, on the running product
    db/                     our tables (run at Postgres init after the course's world/db scripts)
    generator/              seeded data generator + checks
    pipeline/               the 18:30 DAG: tests, forecast, newsvendor
    restock/                the 20:00 ordering service + the manager's screen + the outbox relay
    notify/                 from the course lab: supplier + manager messages, reads the queue
    hub/                    the course's Control Room with our Restock panel (the dashboard)
  analysis/
    backtest.py             model vs fallback over the same weeks (our main number)
  world/                    copied from the course, unchanged (read as ../world)
```

---

## 6. Build order (until Thu 3 Dec)

1. **Mon** — repo, `packaged_app/` from the lab, generator + checks, send `ASSUMPTIONS.md` to the professor.
2. **Tue** — pipeline (tests → forecast → newsvendor), fallback, **backtest: our main number**.
3. **Wed** — restock + outbox/queue + notify + dashboard; run and time the three drills.
4. **Thu** — docs, slides (business → architecture → operations → cloud), test on a clean laptop, send.

If time runs short: steps 1–2 plus an order that leaves at 20:00 already make a working product.

## Status

| Part | Owner | Status |
| --- | --- | --- |
| `packaged_app/` | ........ | works end to end (levels 1 and 2), one command; limits in `packaged_app/README.md` |
| `analysis/backtest.py` | ........ | done: `python analysis/backtest.py` → `docs/backtest.md`, `docs/backtest.png` |
| `docs/BUSINESS.md`, `docs/ARCHITECTURE.md`, `docs/CLOUD.md` | ........ | BUSINESS: KPIs measured; ARCHITECTURE: box by box, one evening step by step; CLOUD: plan and bill (≈ 109 € / month, prices read 1 Dec) |
| `docs/OPERATIONS.md` | ........ | drills run and timed (1 Dec) |
