# Cloud plan

Owner: ........   Cloud provider: Google Cloud (as in the course) — to confirm against one other provider.

We deploy nothing: this is the plan. The curveball: "Your CTO wants Popote in the cloud next month with 300 EUR a
month. What runs where, what stays off, what is public and what is private?"

## Box by box

| Box | Managed or run by us | Which service | Scale to zero or always on | Public or private | Cost per month |
| --- | --- | --- | --- | --- | --- |
| Postgres | managed | Cloud SQL (smallest) | always on | private | ........ (price + date) |
| Lake | managed | Cloud Storage | — | private | ........ |
| Pipeline (18:30) | managed | Cloud Run job + Cloud Scheduler | runs ~minutes a day | private | ........ |
| restock | managed | Cloud Run | min 1 instance 18:00–20:30, else zero | public (manager screen, behind login) | ........ |
| Outbox relay + queue | managed | Pub/Sub | — | private | ........ |
| notify | managed | Cloud Run | scale to zero | private | ........ |
| Dashboard | managed | Cloud Run | scale to zero | public behind login | ........ |

## The network

- **One public front door:** restock's manager screen and the dashboard, behind authentication.
- **Private:** everything else, called by service account (IAM, least privilege).

## Scale to zero, cold starts

- restock must not cold-start at 19:59 → minimum one instance during the evening window only.

## The cost

- Every price from the provider's pricing page, with the date read. Total: ........ € / month; biggest line: ........
- **What stops the bill:** max instances per service + a budget with a hard action; alerts only warn.

## What we would watch

- Share of fallback orders, pipeline duration, € per day. First action if the bill doubles: ........
