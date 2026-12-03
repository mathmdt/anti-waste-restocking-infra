# Architecture (on localhost)

Owner: Lucas   Group: 3   Modules picked: data pipeline (S2), services (S3), resilience (S4)

## The product in two sentences

- The managers of Popote's three dark stores get, every evening, the quantity of fresh products to order for tomorrow. It balances waste against stock-outs, and the order always leaves at 20:00, even when part of the system fails.

## The functional view (step 3\)

| Step | Who starts it | Data it needs | How fresh |
| :---- | :---- | :---- | :---- |
| Record orders and "missing item" tickets | customers | — | live |
| Check today's sales | pipeline, 18:30 | today's sales | same day |
| Forecast tomorrow's demand per store × category | pipeline | last 8 same weekdays | same day |
| Compute the quantity to order (newsvendor) | pipeline | forecast \+ costs | same day |
| Correct a quantity | store manager | suggested order | until 19:59 |
| Send the order to the supplier (forecast or fallback) | restock, 20:00 | suggested or fallback order | same day |
| Measure € thrown away and stock-outs | dashboard | sales, stock, expiry | next day |

## The system view (high level)

See the diagram in the [README](../README.md#3-the-architecture). Keep an Excalidraw version and a PNG export in `docs/` for the slides.

## The detailed architecture (low level)

- **Load balancer:** none needed at 3 stores — restock runs as one copy (one request per manager per evening).  
- **Orchestrator:** the pipeline DAG, daily at 18:30: ingest → data tests → forecast → newsvendor → sanity test → write `suggested_orders`. Each step waits for the previous one's success.  
- **Where data lives:** Postgres (orders, order lines, tickets, stock, suggested\_orders, corrections, outbox) on a named volume · the lake (MinIO bucket, Parquet) on a named volume · nothing important in memory.  
- **Public / private:** only the dashboard and restock's manager screen have a published port (127.0.0.1). Postgres, MinIO, the pipeline and notify stay private on the compose network.  
- **Arrows:** see "Box by box".

## Box by box

### Generator (job)

- Completes the course data: order lines, evening stock, expiry. Seeded. Run once before everything.  
- Writes into Postgres. Survives `docker compose down` (volume); `down -v` deletes the data → run it again.

### Postgres (store)

- Called by the pipeline, restock, the dashboard. Keeps everything on the `db_data` volume.  
- **When down:** no forecast, no fallback, no order. The customer of the product (the manager) gets nothing. First action: restart, check disk. Our single point of failure.

### Lake — MinIO (bucket)

- Written and read by the pipeline. **When down:** the forecast cannot run → fallback at 20:00.

### Pipeline (job)

- Reads Postgres and the lake, writes `suggested_orders` (status `ready`). Pulled data, nightly.  
- **When down or late:** no `ready` order → restock sends the fallback; the manager is alerted.

### restock (service)

- Called by the manager (`GET /orders/...`, `POST /corrections`); calls nothing synchronously at 20:00 — it writes the order and its outbox message in one transaction.  
- **When down:** the manager cannot see or correct the order. If restock is down during the 20:00 minute, **no order leaves**: its scheduler fires only within that minute and does not catch up after a restart. First action: restart restock, then send the order by hand (`POST /publish`, or *Send now* on the manager's screen). Not drilled.

### Outbox \+ queue

- The relay reads the outbox and pushes to the queue; key `store + date` makes a duplicate harmless.  
- **Lost / doubled / late:** never lost (outbox), doubled \= ignored (key), late \= notify sends when it is back.

### notify (service)

- Sends the order to the supplier, tells the manager, alerts when the fallback was used.

### Dashboard (service)

- Reads Postgres. **When down:** nothing breaks; we lose visibility.

## How to start it

- The one command is in [`packaged_app/README.md`](../packaged_app/README.md).  
- What does not work yet (details in [`packaged_app/README.md`](../packaged_app/README.md#what-doesnt-work-yet)):  
  - Postgres down \= no order at all, not even the fallback (it is computed from Postgres). Not drilled.  
  - restock down at 20:00 \= no order (no catch-up after a restart). Not drilled.  
  - The manager's corrections are logged (`corrections`) but the model does not learn from them yet.  
  - The business day is fixed (the course data ends on 5 Nov): the demo uses the manual triggers.  
  - The sanity test stops the whole run, so all three stores get the fallback, not only the one with the absurd number.  
  - The stock-out guardrail is estimated in missing units, not in real "missing item" tickets.  
  - No login: anyone on the laptop can correct an order or trigger the deadline.  
  - Level 3 (markdown at 17:00, weather, transfers between stores, monthly report) is in the docs only.