# Model card: churn-xgb 1.0

**What it predicts.** The probability that a Popote customer does **not** order in the next 30
days ("churn risk"). Used by the `churn` service to put customers into segments; marketing sends
a 20% coupon to the "at risk" segment (risk at or above 0.6).

**Data.** Synthetic: 2,000 customers of `world/data/customers.json` with a year of orders,
deliveries and complaints (`make_customers.py`). Examples are made at 4 past dates (30, 60, 90 and
120 days before 6 Nov 2026) from what was known before each date; label = no order in the 30 days
after. Customers gone for more than 120 days are left out (a rule calls them "lost").

| | |
|---|---|
| Examples | 3629 train, 1180 test (split by customer) |
| Churn share | 39.2% |
| **Test AUC** | **0.845** (train 0.863) |
| Baseline: days since last order alone | AUC 0.823 |
| Speed | 0.154 ms per customer on one CPU core (XGBoost 2.1.4, 100 trees of depth 3) |
| File | `model.json`, 97 KB |

**What matters most** (share of the gain):

- `orders_30d`: 33.9%
- `recency_days`: 32.5%
- `orders_90d`: 6.7%
- `orders_365d`: 5.8%
- `days_since_complaint`: 4.6%
- `avg_delay_last5_min`: 3.9%
- `tenure_days`: 3.2%
- `avg_basket_eur`: 2.8%
- `delivery_minutes`: 2.6%
- `late_share_90d`: 2.4%
- `complaints_90d`: 1.5%

**Two customers the labs use** (scored on 6 Nov 2026 with the full history):

- C-0007 Karim Haddad: risk 0.09, segment `loyal` (last order 2026-11-01T19:03, 32 orders in 90 days, 0 complaint(s))
- C-0042 Ines Moreau: risk 0.93, segment `at_risk` (last order 2026-09-22T19:57, 10 orders in 90 days, 1 complaint(s))

**Limits.** Synthetic customers follow simple rules (lateness and complaints make people leave).
Note how far a one-line rule goes: "days since the last order" alone already reaches AUC
0.823; the model adds a little on top. The model does not know about prices,
competitors or the weather. It ages: session 7 retrains it and asks whether to ship the new one.

Rebuild (deterministic, no install on the laptop): see world/README.md.
