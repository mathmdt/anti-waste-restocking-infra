# Business case

Owner: ........

Steps 1 and 2 of the method. Margaux's first two questions: whose problem is it, and what does it cost us
today? What does your product change, and how will we know?

## The pain

- **Who:** the managers of Popote's 3 dark stores order fresh products (bread, fruit and vegetables, dairy) every
  evening by gut feeling.
- **What it costs:** about **4.8 %** of fresh sales thrown away (bread 8.0 %, fruit and vegetables 4.8 %, dairy
  1.5 %, see [`ASSUMPTIONS.md`](../ASSUMPTIONS.md)), plus "missing item" tickets when they order too little.
- **In euros:** ........ € of fresh sales per store per day (from our data) × 4.8 % = ........ € thrown away per
  store per month. *(Illustration: 1,000 € a day → about 1,440 € a month per store.)*

## The decision your product changes

- **Decision:** the quantity of each fresh category to order for tomorrow, per store.
- **Who, how often:** the store manager, every evening, before the supplier deadline at 20:00.
- **Baseline (today, without the product):** gut feeling; in our backtest, the fallback "average of the same
  weekday over the last 4 weeks".

## How we'll know it works

| | What | Today (fallback, backtest) | Target |
| --- | --- | --- | --- |
| Business metric | € of fresh products thrown away per store per week | ........ | −25 % |
| Guardrail | "missing item" tickets per 100 orders | ........ | not higher |

- **Proof:** backtest over the same weeks, model against the fallback. In production: one pilot store against
  the other two for 4 weeks.

## The value line

- In words: € of waste avoided − € of extra stock-outs (lost margin + penalty) − running cost of the product.

| Assumption | Value | Source |
| --- | --- | --- |
| Waste rate of fresh products | 4.8 % of fresh sales | Sourced, `ASSUMPTIONS.md` §1 |
| Gross margin on fresh products | 40 % | Assumed from OPM range 35–59 %, `ASSUMPTIONS.md` §2 |
| Penalty per missing unit | 0.50 € | Assumed, `ASSUMPTIONS.md` §2 |
| Fresh sales per store per day | ........ | Course data (generated lines) |

- **Wrong by half:** with a waste rate of 2.4 %, the monthly pain and the −25 % gain are halved
  (........ € instead of ........ €). Does the product still pay for its running cost? ........

## Risks

- **Personal data:** none needed — the forecast works on aggregated sales per store × day × category, never per
  customer.
- **Fairness:** a store with less history (or a new one) gets worse forecasts → it uses the fallback until it has
  8 weeks of data.
- **When the model is wrong:** the manager can correct any quantity before 20:00; a forecast above 3 × the usual
  is blocked; if the pipeline fails, the fallback is sent and the manager is told.
