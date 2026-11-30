# Anti-waste restocking

Group: 3   Owner of `packaged_app/`: ........   Modules: data pipeline (S2), services (S3), resilience (S4)

Every evening, each of Popote's three dark stores gets the quantity of fresh products to order for tomorrow, and
the order always leaves at 20:00.

> **Build notes (delete before sending):** start from the course lab (`lab7/` or the lab of your main module):
> copy its `docker-compose.yml` blocks for `postgres`, `minio`, `notify` and `hub` into ours, keep `world/` at the
> repo root (read as `../world`), delete `notebook`, `churn-cloud` and any service we don't use. Then
> `docker compose config` must pass.

## Start it (one command)

```bash
cd packaged_app
docker compose up -d --build --wait
```

It takes about ........ minutes the first time (measured on ........).

## Open

- http://localhost:8000 (the dashboard)
- http://localhost:8060/docs (restock: tomorrow's orders, corrections)

## Three things to try

1. See tomorrow's suggested order for store S1: `GET http://localhost:8060/orders/S1/<tomorrow>`
2. Correct a quantity: `POST /corrections` and see it logged.
3. Stop the pipeline (`docker compose stop pipeline`), trigger the deadline (`POST /publish`), and see the
   fallback order go out with an alert.

## What doesn't work yet

- ........

## Stop it

```bash
docker compose down        # docker compose down -v also deletes the volumes
```
