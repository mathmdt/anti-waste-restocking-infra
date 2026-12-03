# Business case

Owner: ........

Steps 1 and 2 of the method. Margaux's first two questions: whose problem is it, and what does it cost us
today? What does your product change, and how will we know?

## The pain

- **Who:** the managers of Popote's 3 dark stores order fresh products (bread, fruit and vegetables, dairy) every
  evening by gut feeling.
- **What it costs:** about **4.8 %** of fresh sales thrown away (bread 8.0 %, fruit and vegetables 4.8 %, dairy
  1.5 %, see [`ASSUMPTIONS.md`](../ASSUMPTIONS.md)), plus "missing item" tickets when they order too little.
- **In euros:** 369 € of fresh sales per store per day (from our data) × 4.8 % = 17.7 € a day, about 531 € thrown away per store per month (30 days), 1,594 € a month for the three stores. Per store: S1 298 €, S2 366 €, S3 443 € of fresh sales a day. Per category (all stores): bread 119 €, fruit and vegetables 161 €, dairy 90 € a day. Measured on 2 Dec 2026 on the generated order_lines (seed 42, 1,095 store-days): SELECT avg(eur) FROM (SELECT store_id, day, sum(qty*unit_price) eur FROM order_lines GROUP BY 1,2).

## The decision your product changes

- **Decision:** the quantity of each fresh category to order for tomorrow, per store.
- **Who, how often:** the store manager, every evening, before the supplier deadline at 20:00.
- **Baseline (today, without the product):** gut feeling; in our backtest, the fallback "average of the same
  weekday over the last 4 weeks".

## How we'll know it works

| | What | Today (fallback, backtest) | Target |
| --- | --- | --- | --- |
| Business metric | total cost per store per week: € thrown away (purchase price) + € missing (margin + 0.50 €) | 322.4 € | below the fallback — backtest: **313.2 € (−3 %)** |
| Guardrail 1 | € thrown away per store per week | 191.6 € | not higher — backtest: 188.2 € (−2 %) |
| Guardrail 2 | missing units per 100 orders (production: "missing item" tickets per 100 orders) | 36.8 | not higher — backtest: 35.1 (−5 %) |

Measured with `python analysis/backtest.py` on 30 Nov 2026 (seed 42, 44 weeks, 3 stores, same days for both
policies): [`backtest.md`](backtest.md). Why the metric is the total cost and not "−25 % of waste": D2 in
[`DECISIONS.md`](DECISIONS.md).

- **Proof:** backtest over the same weeks, model against the fallback. In production: one pilot store against
  the other two for 4 weeks.

## The value line

- In words: € of waste avoided − € of extra stock-outs (lost margin + penalty) − running cost of the product.

| Assumption | Value | Source |
| --- | --- | --- |
| Waste rate of fresh products | 4.8 % of fresh sales | Sourced, `ASSUMPTIONS.md` §1 |
| Gross margin on fresh products | 40 % | Assumed from OPM range 35–59 %, `ASSUMPTIONS.md` §2 |
| Penalty per missing unit | 0.50 € | Assumed, `ASSUMPTIONS.md` §2 |
| Fresh sales per store per day | 369 € (S1 298 €, S2 366 €, S3 443 €) | Course data (generated lines) |


- **The value, in a month: the backtest saves 9.2 € of total cost per store per week (322.4 € → 313.2 €), about 40 € per store per month, 120 € a month for the three stores. The running cost in the cloud is about 15 $ a month (see CLOUD.md). Value line: 120 € − about 14 € = about +106 € a month.

- **Wrong by half: with a waste rate of 2.4 %, the monthly pain and the gain are halved (266 € thrown away per store per month instead of 531 €; a gain of about 60 € a month for the three stores instead of 120 €). Does the product still pay for its running cost? Yes, but only just: about +46 € a month. The gain also depends on the 0.50 € stock-out penalty (see the sensitivity table in backtest.md): the case rests more on "the order always leaves at 20:00" than on the euros saved.

## Risks

- **Personal data:** none needed — the forecast works on aggregated sales per store × day × category, never per
  customer.
- **Fairness:** a store with less history (or a new one) gets worse forecasts → it uses the fallback until it has
  8 weeks of data.
- **When the model is wrong:** the manager can correct any quantity before 20:00; a forecast above 3 × the usual
  is blocked; if the pipeline fails, the fallback is sent and the manager is told.
