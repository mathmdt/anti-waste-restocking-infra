# Assumptions

Every number we invent or borrow, with its source. Shared with the professor before the oral so that each one can
be challenged. The generator (`packaged_app/generator/config.yaml`) reads the same values: change them here
**and** there.

Legend — **Sourced**: from a published study · **Course data**: measured on Popote's data · **Assumed**: our
choice, with the reason.

---

## 1. Waste rate of fresh products (casse)

Definition: products removed from sale because expired or damaged, as a % of the category's sales. Excludes theft
and till errors.

| Category | Rate used | Type | Main source | Cross-check |
| --- | --- | --- | --- | --- |
| Bread | **8.0 %** | Sourced | Department shrink table, US supermarkets (Too Good To Go) | 8.5 % — FMI 2019 benchmark, in-store bakery |
| Fruit and vegetables | **4.8 %** | Sourced | same table | 4.8 % — USDA ERS (Buzby et al., 2015); 5.2 % — Sealed Air / Progressive Grocer |
| Dairy | **1.5 %** | Sourced | same table | 2.3 % — Sealed Air / Progressive Grocer |
| **Average (business case)** | **4.8 %** | Computed | (8.0 + 4.8 + 1.5) / 3 | — |

- The generator keeps the **three rates separate**: bread must be thrown away far more often than yoghurt.
- **French check:** in French supermarkets, waste reaches up to 3.8 % of the fruit-and-vegetable department's
  sales (Phenix 2022 barometer). Same order of magnitude.
- **Limits:** US supermarkets, not Paris dark stores; smaller volumes tend to push waste up, so 4.8 % is not
  exaggerated. The main table does not name its original study, hence the cross-check on every rate.
- **Wrong by half:** 2.4 % instead of 4.8 % → the pain and the gain are halved (worked out in `docs/BUSINESS.md`).

## 2. Prices and costs (for the newsvendor)

| Assumption | Value | Type | Why |
| --- | --- | --- | --- |
| Selling price of a product | catalogue price in `world/products.json` | Course data | Already in the course data |
| Purchase price | selling price × (1 − 40 %) | Assumed | Gross margin on fresh food in French supermarkets ranges 35–59 % for fruit and vegetables (Observatoire des prix et des marges, via LSA); we take a round 40 % for all three categories |
| Cost of one unit thrown away (Co) | purchase price | Assumed | A thrown unit loses what we paid for it; no resale (no markdown in levels 1–2) |
| Cost of one unit missing (Cu) | unit margin + 0.50 € | Assumed | The lost margin, plus a penalty for an unhappy customer (ticket, risk of leaving). 0.50 € is a placeholder to test in the backtest |
| Critical ratio | Cu / (Cu + Co) | Formula | Newsvendor: order the demand quantile at this ratio |

Example, a 1.20 € baguette: Co = 0.72 €, Cu = 0.48 + 0.50 = 0.98 € → ratio ≈ 0.58 → order the quantity that demand
exceeds about 4 days in 10.

## 3. Demand patterns the generator creates

| Assumption | Value | Type | Check that proves it in the data |
| --- | --- | --- | --- |
| Share of an order spent on fresh products | to set from the catalogue mix (proposal: 30–40 %) | Assumed | Generated lines add up to each order's real total |
| Split between bread / fruit-veg / dairy | to set (proposal: 30 / 45 / 25 % of fresh spend) | Assumed | Shown in `checks.py` output |
| Weekend effect on bread | +30 % on Saturday and Sunday | Assumed | Bread sold per order is higher on weekends |
| Shelf life | bread 1 day · fruit-veg 3–5 days · dairy 10–20 days | Assumed | Expiry dates in the generated stock |
| Stock-outs | days where generated evening stock hits 0 | Course data | They match days with "missing item" tickets |
| History length | the whole period of the course's orders (at least 8 weeks) | Course data | Needed for 8 same-weekday quantiles |
| Random seed | 42 | Rule | Same data on every run |
| Category of a stock-out | the "missing item" ticket does not say which product: one category is drawn per ticket store-day, weighted by the spend split (30 / 45 / 25) | Assumed | `checks.py` check 3 |
| Size of a stock-out | units missing = 5–15 % of the category's sales that day | Assumed | — (only feeds `demand = sold + missing`) |
| One batch per day | each day's delivery is one batch; what is left at closing is thrown at its expiry, nothing carries over to the next day (the same one-period view as the newsvendor) | Assumed (simplification) | `daily_stock.thrown`, `expiry_day` |

## 4. Operations

| Assumption | Value | Type | Why |
| --- | --- | --- | --- |
| Supplier deadline | 20:00 every evening | Assumed (from the professor's feedback) | It is our SLO |
| Pipeline start | 18:30 | Our choice | 90 minutes of margin before the deadline |
| Fallback | average of the same weekday over the last 4 weeks | Our choice | Simple, always computable, it is also our baseline |
| Sanity limit | a quantity above 3 × the usual is blocked | From the professor's feedback | Catches absurd forecasts |

---

## Sources

1. Too Good To Go — Grocery shrink (department shrink table): https://www.toogoodtogo.com/en-us/blog/grocery-shrink
2. Yoobic, citing the FMI 2019 benchmark (in-store bakery shrink 8.5 % of sales): https://yoobic.com/?p=32129
3. Buzby et al., USDA ERS, *Agriculture* (MDPI), 2015 (produce departments 4.8 % of sales): https://mdpi.com/2077-0472/5/3/626
4. Sealed Air / Progressive Grocer — Retail Food Waste Executive Summary: https://hackingfoodwaste.nmsu.edu/documents/Retail-Food-Waste-Executive-Summary.pdf
5. Réussir — Phenix 2022 anti-waste barometer (France, fruit and vegetables 3.8 %): https://reussir.fr/fruits-legumes/reduction-du-gaspillage-des-fruits-et-legumes-les-pistes-developpees-en-distribution
6. LSA — gross margins on fresh fruit and vegetables in supermarkets (35–59 %): https://www.lsa-conso.fr/les-marges-des-distributeurs-encore-pointees-du-doigt,122938
