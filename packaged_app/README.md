# Anti-waste restocking — the product

Group: 3   Owner of `packaged_app/`: ........   Modules: data pipeline (S2), services (S3), resilience (S4)

Every evening, each of Popote's three dark stores gets the quantity of fresh products (bread, fruit and
vegetables, dairy) to order for tomorrow, and the order always leaves at 20:00 — the model's order if the 18:30
pipeline made it, otherwise the fallback, with an alert to the store manager.

## Start it (one command)

Needs Docker (Desktop) and nothing else. From a fresh clone:

```bash
cd packaged_app
docker compose up -d --build --wait
```

The first time it takes about **1 min 40 s**: 70 s to build the five images (`docker compose build --no-cache`)
and 29 s to start, measured on a fresh clone on 1 Dec 2026 (MacBook, Docker Desktop, 8 CPUs, 5.8 GB). That laptop
already had the base images (python, Postgres, MinIO, Redis); on one that has none, add their download.
Afterwards about 20–25 s. On start the generator fills Postgres (seeded, about 10 s), checks its data, and the pipeline runs once,
so tomorrow's orders are already `ready` when the command returns.

## Open

- **http://localhost:8000** — the dashboard (the course's hub): model vs fallback, share of fallback orders,
  pipeline runs, tonight's order, and the health of every service
- **http://localhost:8060** — the store manager's screen: tomorrow's order per store (blue = ready, orange =
  backup order, green = sent), changes, messages
- http://localhost:8060/docs — the restock API

Only these two ports are open, on 127.0.0.1. Postgres, MinIO, the queue, the pipeline and notify are private.

The world's "today" is **Fri 6 Nov 2026** (the course data ends on Thu 5 Nov), so tomorrow is **Sat 7 Nov 2026**.

## Three things to try

1. **See tomorrow's order.** Open http://localhost:8060: the screen reads *Fresh order for Saturday 7 November*
   and the three stores are **blue**, marked *Ready — check before 20:00*. Each card shows *Our suggestion* (the
   model), the *Usual amount* (the fallback: same weekday, last 4 weeks) and *You order* (what will be sent).
   Click *Why this number?* under *Bread*: the last 8 Saturdays' demand, why we suggest this quantity (the cost of
   an unsold unit vs a missing one) and how the usual amount is computed, all from the real data. Same in JSON:
   `curl http://localhost:8060/orders/S1/2026-11-07` and `curl http://localhost:8060/orders/S1/2026-11-07/why`
2. **Correct a quantity.** On the screen, change S1's bread to 50: the box turns yellow, *Not saved yet*. Click
   *Save my changes* (active only when something changed): the box shows *Changed by you at …*. Or with curl:
   `curl -X POST http://localhost:8060/corrections -H 'Content-Type: application/json' -d '{"store":"S1","day":"2026-11-07","category":"bread","quantity":50,"reason":"school fair"}'`.
   The correction is stored (table `corrections`).
3. **Break the pipeline and watch the backup order leave.** Delete yesterday's sales and rerun the 18:30 pipeline:

   ```bash
   docker compose exec db psql -U popote -d popote -c "DELETE FROM order_lines WHERE day = '2026-11-05'"
   docker compose exec pipeline python dag.py
   ```

   The run stops at the freshness test (`yesterday's sales (2026-11-05) did not arrive…`). Within 5 s the three
   cards turn **orange**, *Backup order*, with the reason in plain words: *Our forecast is not available tonight:
   yesterday's sales did not arrive. We will send your usual order instead.* Then trigger the 20:00 deadline: click
   *Demo: send now (simulates 20:00)* at the bottom of the screen (or `curl -X POST http://localhost:8060/publish`).
   The cards turn **green**, *Sent at … · Backup order*, each manager gets a red **Alert** in *Messages* saying why,
   and the dashboard shows 100 % fallback orders and the failed run. Click again: *Nothing new to send* (one order
   per store and day).

The three failure drills, timed, with the real scheduler: `./drills.sh late`, `./drills.sh missing-sales`,
`./drills.sh lake-down` (about 2.5 minutes each; results in `docs/OPERATIONS.md`).

## What doesn't work yet

- **Postgres down = no order at all**, not even the fallback (it is computed from Postgres). Not drilled.
- **The business day is fixed.** The course data ends on 5 Nov, so the pipeline (daily at 18:30, Paris time) and
  the deadline (daily at 20:00) always work on delivery day 7 Nov. Once that order has left, the next evenings send
  nothing new (one order per store and day). For a demo, use the manual triggers above.
- **No real supplier and no real phone.** notify writes the supplier's order in its log
  (`docker compose logs notify`) and keeps the managers' messages in memory: a restart of notify forgets them (the
  orders stay in Postgres).
- **notify takes a message off the queue before handling it:** a crash in between loses that message (the order
  is still in `published_orders` and `outbox`, it can be replayed by hand).
- **The stock-out guardrail is estimated:** the backtest and the dashboard count missing units per 100 orders, not
  "missing item" tickets. And over the last 8 weeks the model misses 4 % more units than the fallback (it is
  cheaper in total: −6 %): the guardrail is not met there.
- **The sanity test stops the whole run** when one store × category is above 3 × the usual, so the three stores
  get the fallback, not only the one with the absurd number.
- **Every `docker compose up` reruns the generator**, which reloads the generated tables (same seeded data): a
  manual change to `order_lines` (like thing 3) is undone by the next `up`.
- **No login:** anyone on the laptop can correct an order or trigger the deadline.
- **Not built (level 3, in the docs only):** forecast error on the dashboard, markdown at 17:00, weather,
  transfers between stores, the monthly report.
- The hub still runs the course's city simulation inside (its panels are hidden): 3–4 % of a CPU at rest.

## Stop it

```bash
docker compose down -v     # removes the containers, the network and every volume (all named): nothing left
```

Add `--rmi local` to also remove the five images built here.
