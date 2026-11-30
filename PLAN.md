# Business case — Anti-waste restocking

Group: 3   Members: Mathilde Maudet, Santiago Pastrana, Lucas Duthu Paloumet

One page, not graded. Keep it at the root of the repository until the oral (session log at the bottom).

## The idea and its twist

- **Close to card N** (the store manager's brief), focused on fresh food: every evening, each dark store gets
  the quantity of fresh products to order for tomorrow, based on forecast demand.
- **Our twist: we optimise waste AND stockouts together.** Ordering too much throws margin away; ordering too
  little creates "missing item" tickets and loses customers. The product picks the quantity that minimises
  both, with a cost in euros for each (the newsvendor ratio).
- **The order always leaves at 20:00**: if the pipeline is late or the data is wrong, the fallback goes out and
  the manager is told.

## The pain (step 1)

- **Whose problem:** the managers of the 3 dark stores, who order fresh products every evening by gut feeling.
- **What it costs today:** unsold products thrown away (lost margin) and stockouts. Stockouts are visible in
  the data: "missing item" tickets already exist per order and per store.
- **Waste rate:** 4.8 % of fresh sales on average (bread 8.0 %, fruit and vegetables 4.8 %, dairy 1.5 %),
  sourced and cross-checked in [`ASSUMPTIONS.md`](ASSUMPTIONS.md).
- **The decision that changes:** how much of each fresh category to order, per store, for tomorrow.

## The KPIs (step 2)

- **Business metric:** total cost of the fresh order per store per week = € thrown away + € of stock-outs
  (lost margin + penalty). **Target: below the fallback; backtest −3 %.** Changed on 30 Nov after the
  backtest: the first target (−25 % of € thrown away) is not reachable without raising stock-outs (see
  `docs/DECISIONS.md`, D2); it stays a hypothesis for the pilot.
- **Guardrails:** neither part goes up vs the fallback: € thrown away, and stock-outs (missing units per 100
  orders in the backtest; "missing item" tickets per 100 orders in production).
- **How we prove it moved:** backtest over the same weeks, model against the fallback ("same weekday, last 4
  weeks"); in production, one pilot store against the other two over the same period.

## The bricks we think we'll use (step 5)

| Brick (and its session) | Why we need it |
| --- | --- |
| seeded data generator (S2) | order lines, stock and expiry the course data does not have |
| nightly pipeline + lake + warehouse (S2) | sales history per store, day and category |
| data tests (S2) | block the order if yesterday's sales are missing or absurd |
| quantile forecast + newsvendor (classic ML, S1) | tomorrow's quantity to order |
| restock service with a 20:00 deadline, outbox + queue (S3, S4) | the order always leaves on time, never lost, never twice |
| dashboard + notify (S3) | the suggested order sent to the manager every evening, alerts on fallback |
| model loop (S6) | retrain when the forecast error grows (seasons, holidays) |

**Plan for when the model is wrong:** fall back to the average of the same weekday over the last 4 weeks;
the manager can always correct the quantity; a forecast more than 3 × the usual is blocked.

## Who owns what

Group of three: as the course rule says, BUSINESS is merged into the ARCHITECTURE owner's part.

| Member | Part owned |
| --- | --- |
| ........ | `packaged_app/` |
| ........ | `docs/BUSINESS.md`, `docs/ARCHITECTURE.md` and `docs/CLOUD.md` |
| ........ | `docs/OPERATIONS.md` |

---

## Session log (three lines after each session)

| Session | Worth bringing in | To watch out for | What we change |
| --- | --- | --- | --- |
| S3 | | | |
| S4 | | | |
| S5 | | | |
| S6 | | | |
| S7 | Professor's feedback: a deadline (20:00) is our SLO; generated data must be seeded and its assumptions written | Credibility of generated data | Added the 20:00 deadline, the fallback path and `ASSUMPTIONS.md` (30 Nov) |
| S8 | | | |
