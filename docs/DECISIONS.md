# Decisions

Owner: shared — each member writes the decisions of their part.

Two parts: **our numbers** first (what we measured), then **one entry per decision**. A number counts only if we
measured it and say where (command, notebook cell, dashboard panel) and when.

---

## Our numbers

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
