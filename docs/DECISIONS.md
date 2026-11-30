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
| € thrown away per store per week | fallback: ........ | model: ........ | `analysis/backtest.py` | |
| "Missing item" tickets per 100 orders | fallback: ........ | model: ........ | `analysis/backtest.py` | |
| Pipeline duration (18:30 run) | | | pipeline logs | |

What surprised us: ........

### Module 2: the 20:00 order (restock, outbox, queue)

| What we measured | Value | Where and how | Date |
| --- | --- | --- | --- |
| Time from 20:00 to order in the queue | | restock logs | |
| Drill "pipeline late": order sent at 20:00? | | `docker compose stop pipeline` | |

### The whole product

| What we measured | Value | Where and how | Date |
| --- | --- | --- | --- |
| memory of all boxes at rest | | `docker stats` | |
| one request end to end (`GET /orders/...`) | | | |

---

## The decisions

### D1 · The forecast is a nightly job, not a service

Date and session: 30 Nov, after S7 feedback

**The decision.** Demand is forecast once a day inside the 18:30 DAG; nobody waits for it live.

**The options we dropped.** An online forecast service (one more box to keep alive at 19:59, no benefit for a
once-a-day decision) · a spreadsheet filled by the manager (no measurement, no fallback).

**Our number.** ........

**What breaks first.** A late DAG → covered by the fallback at 20:00; seen in the share of fallback orders.

**With ten times more customers.** Same design; the DAG runs per store in parallel.

### D2 · Quantile forecast + newsvendor, compared with "same weekday, last 4 weeks"

Date and session: ........

**The decision.** Order the demand quantile at the ratio Cu / (Cu + Co) per category.

**The options we dropped.** Order the average forecast (ignores the cost asymmetry) · a gradient-boosting model
(only worth it if it beats the empirical quantile in the backtest).

**Our number.** ........

**What breaks first.** ........

**With ten times more customers.** ........

### D3 · The order goes through an outbox and a queue

Date and session: ........

**The decision.** ........

**The options we dropped.** ........

**Our number.** ........

**What breaks first.** ........

**With ten times more customers.** ........
