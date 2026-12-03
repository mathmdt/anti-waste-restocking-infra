# Operations

Owner: Emma Neumayer

What breaks when we're ten times bigger, and who fixes it at 19:05 on a Friday?

Every number below was measured on our running product (`packaged_app/`, one laptop, Docker Desktop 8 CPUs /
5.8 GB), on **Tue 1 Dec 2026** (Paris time), with the command written next to it.

## What we watch

| Number | Why it matters | Where we read it | Normal value (measured) |
| --- | --- | --- | --- |
| Total cost (€ thrown + € missing) per store per week | the business metric | dashboard, Restock panel | model 279 € vs fallback 296 € (−6 %), last 8 weeks of data |
| € thrown away per store per week | guardrail 1 | dashboard | model 141 € vs fallback 163 € (−13 %), same weeks |
| Missing units per 100 orders ("missing item" tickets in production) | guardrail 2 | dashboard | model 43.4 vs fallback 41.9 (**+4 %**: above the guardrail on these 8 weeks) |
| Forecast error (actual vs forecast) per category | the model ages | not built yet | — |
| Pipeline duration and status | the deadline | dashboard (pipeline runs), `pipeline_runs` table | 0.18 s median (0.11–0.87 s, 6 runs); 3.6 s for the first run, which fills the lake (365 days) |
| Share of orders sent as fallback | the system's health | dashboard | 0 % on a normal day |
| Queue depth after 20:00 | the order left | dashboard System panel (queue relay), `outbox.sent_at` | 0: every order is in the queue 0.35–1.51 s after the deadline |

## Our promise

- **SLO:** 100 % of orders in the supplier's queue within 5 s after 20:00, every evening, of which at least 95 %
  come from the model (a fallback evening is allowed, never a missed evening).
- **SLI:** `outbox.sent_at − 20:00` per store, and `published_orders.source` (model or fallback).
- **Measured:** 0.35 to 1.51 s after the deadline in the four runs below (normal + three drills), 12 orders out
  of 12 on time. The scheduler checks the clock every second, so the order is published 0.1–1.1 s after 20:00:00
  and the relay (polling every 0.5 s) puts it in the queue up to 0.5 s later.
- If the supplier's deadline is strictly *before* 20:00, set `PUBLISH_AT=19:59` (one variable in the compose file).

## The three likeliest failures

| Failure | How we see it (the alert) | What the manager sees | First action, and who does it |
| --- | --- | --- | --- |
| 1. Pipeline late at 19:55 | the run is still `running` in the dashboard; at 20:00 the fallback leaves | "Fallback order sent for … the pipeline (run N) was still running at the deadline" | nothing urgent: the order left; the data owner looks at why the run was slow before the next 18:30 |
| 2. Yesterday's sales missing | the freshness test stops the run (`failed` at `tests`, red in the dashboard) | "Fallback order sent … stopped at 'tests': yesterday's sales (2026-11-05) did not arrive for store(s) S1, S2, S3" | the data owner checks the ingest; once the sales arrive, rerun the DAG (`docker compose exec pipeline python dag.py`) |
| 3. Postgres down | every service errors; the System panel shows restock down | no order screen, **no order at 20:00**: the fallback reads Postgres too | restart `db`, check the disk; **not drilled**: this is our weakest point (see the README) |

**Drills run on our product** (broken, seen, brought back, timed). Each one starts from a fresh stack and uses the
real 20:00 scheduler, with `PUBLISH_AT` set two minutes ahead. Command: `cd packaged_app && ./drills.sh <drill>`.

| Drill | What we broke | Order that left | In the queue after the deadline | What the manager saw | Back to normal | Date |
| --- | --- | --- | --- | --- | --- | --- |
| Normal (reference) | nothing | model, 3 stores | 1.51 s | "Order sent for 2026-11-07: bread 42, fruit & veg 57, dairy 24" | — | 1 Dec, 16:09 |
| 1. Pipeline late | a run started 67 s before the deadline needs 180 s (`dag.py --delay-s`) | **fallback**, 3 stores | 0.35 s | ALERT "Fallback order sent … the pipeline (run 2) was still running at the deadline" | no action needed; the late run finished 111 s after the deadline, its order was **not** sent (the day's order had left) | 1 Dec, 16:11 |
| 2. Yesterday's sales missing | `DELETE FROM order_lines WHERE day = '2026-11-05'` (222 lines), then the 18:30 run | **fallback**, 3 stores; the DAG stopped at `tests` in 0.09 s | 0.83 s | ALERT "… stopped at 'tests': freshness: yesterday's sales (2026-11-05) did not arrive for store(s) S1, S2, S3 (0 order lines)" | **8 s** from the sales reloaded to a successful run | 1 Dec, 16:17 |
| 3. Forecast down | `docker compose stop minio` (the forecast reads the lake), then the 18:30 run | **fallback**, 3 stores; the DAG stopped at `ingest` after 3 attempts with backoff (24.3 s) | 0.59 s | ALERT "… stopped at 'ingest': the database or the lake (MinIO) did not answer after 3 attempts (MaxRetryError)" | **3 s** from MinIO restarted to a successful run | 1 Dec, 16:21 |
| Queue down at publish | `docker compose stop queue`, then `POST /publish` | fallback (no run that day) | the order waited in the outbox, in the queue **3.8 s** after the queue came back | the normal fallback alert, once | automatic (the relay retries every 0.5 s) | 1 Dec, 14:16 |
| Same order twice in the queue | `LPUSH` a copy of an order already sent | — | — | nothing more: notify logged "duplicate S1:2026-11-08 ignored" | automatic | 1 Dec, 14:16 |
| Publish twice | `POST /publish` twice | one order per store (3 rows in `published_orders`, 3 in `outbox`); second call: `already_published` | — | one message per store | — | 1 Dec, 14:15 |

**Why drill 3 is drill 1 again.** In our design the forecast is not a service: it is a step of the 18:30 DAG.
"The forecast service is down" therefore means "the DAG cannot produce a `ready` order", and restock does what
it does when the DAG is late: the fallback at 20:00 with an alert. We made the forecast fail for real by stopping
its only dependency, the lake. The fallback does not need the lake: it reads Postgres alone.

**What the drills taught us.** (1) A failed run used to leave the previous run's `ready` orders in place: restock
would have sent a stale order. Fixed: each run first withdraws the `ready` orders of its delivery day.
(2) The first version of drill 3 sent the manager `MaxRetryError: HTTPConnectionPool(host='minio'…)`; the reason
is now in plain words, the technical detail stays in the pipeline logs. (3) `docker compose up restock` also
reruns the generator (a dependency), which reloads the sales: harmless (same seeded data) but it silently undid
our drill 2 the first time; the drill script uses `--no-deps`.

## What ages over six months

| What ages | How we notice | Who refreshes it, and how often |
| --- | --- | --- |
| Demand patterns (seasons, holidays) | forecast error grows per category (not on the dashboard yet) | the pipeline recomputes quantiles daily; review monthly |
| Cost assumptions (prices, margin) | catalogue price changes | prices are re-read from the catalogue at every run (mean per category); margin and penalty live in `generator/config.yaml` and `ASSUMPTIONS.md`: the data owner reviews them monthly |

## A new version of the model

- **The bar, set in advance:** a lower total cost than the current model over the last 4 weeks, with € thrown and
  stock-outs not higher, **for each store and each category**.
- **Rollout:** shadow (computed, not sent) for a week → one store → all three. **Going back:** switch to the
  previous version or to the fallback with one setting.

## At ×10

- 30 stores: the DAG runs per store in parallel (today 0.18 s for 3 stores); 30 messages at 20:00 are nothing for
  the queue (the relay moves 100 per pass). Postgres becomes the first bottleneck at 19:00 (orders + pipeline
  reads) → move the pipeline's reads to the lake / a replica.

## Resources at rest

Measured with `docker stats --no-stream` on 1 Dec, 16:21, the stack idle after the drills: **345 MiB for the 7
running containers** — minio 78, pipeline 71, db 54, hub 50, restock 49, notify 39, queue 4 MiB. The hub uses
3–4 % of a CPU at rest because it still runs the course's city simulation (its panels are hidden).
