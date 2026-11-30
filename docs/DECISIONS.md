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
| Pipeline duration (18:30 run) | | | pipeline logs | |

What surprised us: the model barely beats the fallback. With the catalogue's mean prices (bread 3.40 €, fruit-veg
2.82 €, dairy 3.54 €) and a 40 % margin, a missing unit costs less than a thrown one (bread: Cu 1.86 € < Co
2.04 €), so the critical ratio is 0.47–0.49: the newsvendor orders close to the median, which is close to the
fallback's mean. We expected the opposite (Cu > Co, ratio 0.58 with a 1.20 € baguette). Backtest setup: seed 42,
309 scored days (2026-01-01 .. 2026-11-05), 3 stores × 3 categories, same days for both policies.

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

Date and session: ........

**The decision.** ........

**The options we dropped.** ........

**Our number.** ........

**What breaks first.** ........

**With ten times more customers.** ........
