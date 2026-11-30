# Operations

Owner: ........

What breaks when we're ten times bigger, and who fixes it at 19:05 on a Friday?

## What we watch

| Number | Why it matters | Where we read it | Normal value |
| --- | --- | --- | --- |
| € thrown away per store per day | the business metric | dashboard | ........ |
| "Missing item" tickets per 100 orders | the guardrail | dashboard | ........ |
| Forecast error (actual vs forecast) per category | the model ages | dashboard | ........ |
| Pipeline duration and status | the deadline | pipeline logs, dashboard | ........ min, success |
| Share of orders sent as fallback | the system's health | dashboard | 0 % on a normal day |
| Queue depth at 20:01 | the order left | queue / restock logs | 0 |

## Our promise

- **SLO:** 100 % of orders sent to the supplier before 20:00, of which at least ........ % come from the model.
- **SLI:** time the order reaches the queue; source of the order (model or fallback).

## The three likeliest failures

| Failure | How we see it (the alert) | What the manager sees | First action, and who does it |
| --- | --- | --- | --- |
| 1. Pipeline late at 19:55 | no `ready` order at 19:55 | "fallback order sent" message at 20:00 | data owner reruns the DAG; tomorrow's order is fine |
| 2. Yesterday's sales missing | freshness test fails, DAG stops | fallback order + alert | check the ingest, rerun |
| 3. Postgres down | every service errors | no order screen | restart db, check disk; ........ |

**Drills run on our product** (stopped, seen, brought back, timed):

| Drill | Command | What the manager saw | Minutes to come back | Date |
| --- | --- | --- | --- | --- |
| Pipeline late | `docker compose stop pipeline` | | | |
| Sales missing | delete yesterday's lines, rerun | | | |

## What ages over six months

| What ages | How we notice | Who refreshes it, and how often |
| --- | --- | --- |
| Demand patterns (seasons, holidays) | forecast error grows per category | the pipeline recomputes quantiles daily; review monthly |
| Cost assumptions (prices, margin) | catalogue price changes | ........ |

## A new version of the model

- **The bar, set in advance:** fewer € thrown away than the current model over the last 4 weeks, with stock-outs
  not higher, **for each store and each category**.
- **Rollout:** shadow (computed, not sent) for a week → one store → all three. **Going back:** switch to the
  previous version or to the fallback with one setting.

## At ×10

- 30 stores: the DAG runs per store in parallel; Postgres becomes the first bottleneck at 19:00 (orders + pipeline
  reads) → move the pipeline's reads to the lake / a replica.
