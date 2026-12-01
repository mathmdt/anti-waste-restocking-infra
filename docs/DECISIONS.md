# Decisions

Owner: shared — each member writes the decisions of their part.

Two parts: **our numbers** first (what we measured), then **one entry per decision**. A number counts only if we
measured it and say where (command, notebook cell, dashboard panel) and when.

---

## Our numbers

### Module 0: the generated data (professor's three checks)

Measured on 2026-11-30 at 15:23 CET, seed 42, on the course data (33,364 orders, 2025-11-06 .. 2026-11-05).
Command: `cd packaged_app && docker compose up --build generator` (the generator loads Postgres, then runs
`checks.py` on the loaded tables; a failed check makes the container exit 1).

| Check | Result | Status |
| --- | --- | --- |
| 1. Generated lines never exceed the real order | 0 of 33,364 orders over their real total, 0 over their item count; 31,643 orders hold fresh products; fresh share of spend: mean 34.9 %, max 100 % | PASS |
| 2. Weekend effect on bread (+30 % claimed) | bread units per order: 1.032 Mon–Fri, 1.341 Sat–Sun → **+29.9 %** | PASS |
| 3. Stock-out days = "missing item" ticket days | 129 generated stock-out store-days, 129 ticket store-days, 129 in both, 0 without ticket, 0 ticket without stock-out (of 1,095 store-days) | PASS |
| 4. (ours) Realised waste rate vs sourced rate | bread **7.65 %** (8.0 %) · fruit-veg **4.39 %** (4.8 %) · dairy **1.48 %** (1.5 %); tolerance ±20 % of the rate | PASS |
| Same data on every run | 126,331 order lines, 3,285 stock rows; fingerprint `order_lines=7946b5efcd66e9db daily_stock=2edb26512840abf8`, identical on two local runs (byte-identical Parquet) and two compose runs (identical md5 of both Postgres tables) | PASS |

What surprised us: the realised waste rates are a little under the sourced ones (fruit-veg 4.39 % for 4.8 %),
because on a stock-out day the category throws nothing away. Check 3 holds by construction: the generator
places stock-outs on the ticket days (the tickets are the only stock-out signal the course data has); what the
check proves is that no other day got one.

### Module 1: data pipeline and forecast

| What we measured | Before | After | Where and how | Date |
| --- | --- | --- | --- | --- |
| **Total cost per store per week (business metric)** | fallback: 322.4 € | model: **313.2 € (−3 %)** | `python analysis/backtest.py` → `docs/backtest.md` | 2026-11-30 |
| € thrown away per store per week | fallback: 191.6 € | model: 188.2 € (−2 %) | same | 2026-11-30 |
| Missing units per 100 orders | fallback: 36.8 | model: 35.1 (−5 %) | same | 2026-11-30 |
| Days with a stock-out (store × category) | fallback: 41.6 % | model: 41.0 % | same | 2026-11-30 |
| Pipeline duration (18:30 run) | first run, fills the lake (365 days): 3.57 s | next runs: median 0.18 s (0.11–0.87 s, 6 runs) | `pipeline_runs` table, dashboard; `docker compose exec pipeline python dag.py` | 2026-12-01 |

What surprised us: the model barely beats the fallback. With the catalogue's mean prices (bread 3.40 €, fruit-veg
2.82 €, dairy 3.54 €) and a 40 % margin, a missing unit costs less than a thrown one (bread: Cu 1.86 € < Co
2.04 €), so the critical ratio is 0.47–0.49: the newsvendor orders close to the median, which is close to the
fallback's mean. We expected the opposite (Cu > Co, ratio 0.58 with a 1.20 € baguette). Backtest setup: seed 42,
309 scored days (2026-01-01 .. 2026-11-05), 3 stores × 3 categories, same days for both policies.

### Module 2: the 20:00 order (restock, outbox, queue)

| What we measured | Value | Where and how | Date |
| --- | --- | --- | --- |
| Time from 20:00 to order in the queue | 0.35–1.51 s (4 deadlines, 12 orders: 1.51 normal, 0.35 late, 0.83 sales missing, 0.59 lake down) | `./drills.sh <drill>`: `outbox.sent_at` − deadline | 2026-12-01 |
| Publish → supplier line in notify's log | 0.25–0.52 s | notify logs ("SUPPLIER <- order … ms after publish") | 2026-12-01 |
| Drill "pipeline late": order sent at 20:00? | yes: the fallback, in the queue 0.35 s after the deadline, alert to the 3 managers | `./drills.sh late` | 2026-12-01 |
| Drill "yesterday's sales missing" | DAG stopped at `tests` in 0.09 s; fallback in the queue 0.83 s after the deadline; back to normal 8 s after the sales arrived | `./drills.sh missing-sales` | 2026-12-01 |
| Drill "forecast down" (lake stopped) | DAG stopped at `ingest` after 3 attempts (24.3 s); fallback 0.59 s after the deadline; back 3 s after MinIO restarted | `./drills.sh lake-down` | 2026-12-01 |
| Publish twice | 1 order per store (3 rows), second call `already_published` | `POST /publish` twice | 2026-12-01 |
| Queue down at publish | order kept in the outbox, in the queue 3.8 s after the queue restarted | `docker compose stop queue` | 2026-12-01 |

### The whole product

| What we measured | Value | Where and how | Date |
| --- | --- | --- | --- |
| memory of all boxes at rest | 345 MiB for 7 containers (minio 78, pipeline 71, db 54, hub 50, restock 49, notify 39, queue 4) | `docker stats --no-stream`, stack idle | 2026-12-01 16:21 |
| one request end to end (`GET /orders/S1/2026-11-07`) | p50 11.1 ms, p95 23.7 ms direct (8060); p50 14.5 ms, p95 33.5 ms through the hub (8000) | 50 × `curl -w %{time_total}` | 2026-12-01 16:21 |
| `GET /dashboard` (8 weeks scored + runs + tonight) | p50 14.2 ms, p95 23.9 ms | 50 × `curl` | 2026-12-01 16:21 |
| start, one command (images already built) | 19–23 s until every healthcheck passes | `docker compose up -d --build --wait` | 2026-12-01 |
| first start on a fresh clone | 1 min 40 s: build 70 s (`--no-cache`, base images already on the laptop) + start 29 s; `down -v` leaves 0 containers, 0 volumes, 0 networks | fresh `git clone`, `docker compose build --no-cache`, `up -d --wait` | 2026-12-01 16:41 |

---

## The decisions

### D1 · The forecast is a nightly job, not a service

Date and session: 30 Nov, after S7 feedback

**The decision.** Demand is forecast once a day inside the 18:30 DAG; nobody waits for it live.

**The options we dropped.** An online forecast service (one more box to keep alive at 19:59, no benefit for a
once-a-day decision) · a spreadsheet filled by the manager (no measurement, no fallback).

**Our number.** The whole DAG takes 0.18 s (median of 6 runs) once the lake is filled, 3.6 s the first time: a
service kept alive all day for a 0.2 s computation would be waste. Measured 2026-12-01, `pipeline_runs`.

**What breaks first.** A late DAG → covered by the fallback at 20:00; seen in the share of fallback orders.

**With ten times more customers.** Same design; the DAG runs per store in parallel.

### D2 · Quantile forecast + newsvendor, compared with "same weekday, last 4 weeks"

Date and session: 30 Nov, after the backtest (step 2)

**The decision.** Order the demand quantile at the ratio Cu / (Cu + Co) per category, and judge it on the
**total cost** (€ thrown + € missing), not on € thrown alone. Our first KPI was "−25 % of € thrown away"; the
backtest shows the model cannot reach it without raising stock-outs, so the business metric became the total
cost, with € thrown and stock-outs as two guardrails that must not go up.

**The options we dropped.** Keep "−25 % of waste" and lower the stock-out penalty until it is reached: at 0 €
the model throws away 22 % less but misses 19 % more units, the guardrail breaks, and tuning an assumption to hit a
target is not a result (sensitivity table in `docs/backtest.md`) · order the average forecast (ignores the cost
asymmetry) · a gradient-boosting model (only worth it if it beats the empirical quantile in the backtest).

**Our number.** Total cost −3 % (322.4 € → 313.2 € per store per week), € thrown −2 %, missing units −5 %:
`python analysis/backtest.py`, 2026-11-30.

**What breaks first.** The size of the gain: demand per store × day × category is noisy (standard deviation 35–48
% of the mean), so the 4-week average is already a fair guess and the 8-week quantile adds little. The −25 % stays
a hypothesis to test in the pilot (one store against the other two), where the baseline is the manager's gut
feeling, not our fallback.

**With ten times more customers.** Demand per store-day grows, relative noise shrinks, and the quantile becomes
more precise; the computation stays a few seconds (the backtest regenerates and scores a year in about 7 s).

### D3 · The order goes through an outbox and a queue

Date and session: 1 Dec, step 4 (S4: outbox, idempotency)

**The decision.** At 20:00 restock writes the order (`published_orders`, key store + day) and its message
(`outbox`) in ONE transaction; a relay moves the outbox to a Redis queue (the course's `queue` block); notify reads
the queue and remembers the keys it has handled.

**The options we dropped.** restock calls notify directly over HTTP (if notify is down at 20:00, the order is lost
or sent late, and a retry can send it twice) · Kafka (one more heavy box for three messages a day).

**Our number.** Publishing twice gives one order per store; with the queue stopped, the order waited in the
outbox and reached the queue 3.8 s after the queue came back; a copy pushed into the queue was ignored; normal
path: in the queue 0.35–1.51 s after 20:00 (2026-12-01, `./drills.sh`, see OPERATIONS.md).

**What breaks first.** notify takes the message off the queue before handling it: a crash between the two loses
the supplier line (the order itself stays in `published_orders` and `outbox`, so it can be replayed by hand).
And Postgres: without it there is no order at all, not even the fallback.

**With ten times more customers.** 30 stores = 30 messages at 20:00; the relay moves 100 per pass every 0.5 s.
Nothing to change before far more stores.
