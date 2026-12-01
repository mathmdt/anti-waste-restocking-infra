# Cloud plan

Owner: ........   Cloud provider: **Google Cloud**, region **europe-west9 (Paris)**

We deploy nothing: this is the plan we would follow. The S7 curveball: *"Your CTO wants Popote in the cloud next
month with 300 EUR a month. What runs where, what stays off, what is public and what is private?"*

## The answer in five lines

1. **Bill: about 109 € a month** (118.53 $), so 36 % of the 300 € budget. Every price was read on Google's
   pricing pages on 1 Dec 2026 (sources at the bottom).
2. **Almost the whole bill is the database.** Cloud SQL accounts for 118.31 $ of the 118.53 $. We pay for a
   high-availability copy because Postgres is our single point of failure: without it, no order leaves at 20:00.
3. **Everything else sleeps** when nobody calls it (scale to zero) and fits in Google's free tiers. Our product
   works for a few minutes a day: 18:30, a few clicks, then 20:00.
4. **Two public doors, both behind a Google login:** the manager screen and the dashboard. Everything else is
   private and can only be called by a named service account.
5. **The bill is stopped by limits, not by alerts.** Each service has a maximum number of instances, and the
   database has a fixed size. Budget alerts only warn.

Why Google Cloud:
- It is the provider used in the course.
- A Paris region keeps the data in France.
- Cloud Run can scale to zero.
- A login (IAP) can be put directly on a Cloud Run service, for free and without paying for a load balancer.

---

## 1. Box by box: what runs where

From the eight local containers ([`ARCHITECTURE.md`](ARCHITECTURE.md)) to managed services. Each "how often it
runs" figure is what our product does: 1 pipeline run, 1 deadline and a few screen views per evening.

| Local box | In the cloud | Managed? | Scale to zero or always on | Public or private | Cost per month |
| --- | --- | --- | --- | --- | --- |
| `db` (Postgres) | **Cloud SQL for PostgreSQL**, Enterprise edition, 1 vCPU / 3.75 GiB, **high availability** (two zones), 10 GiB SSD, daily backups | managed | **always on** (the only one) | private IP only | **118.31 $** |
| `minio` (the lake) | **Cloud Storage**, one Standard bucket in europe-west9 | managed | nothing to run | private (only the pipeline's service account) | < 0.01 $ |
| `pipeline` (18:30 DAG) | **Cloud Run job** `pipeline`, started by **Cloud Scheduler** at 18:30 Europe/Paris | managed | runs about 1 minute a day | private (no URL at all) | 0 $ (free tier) |
| `restock`: the 20:00 deadline + relay | **Cloud Run job** `publish`, started by Cloud Scheduler at 19:59 and again at 20:05 | managed | runs about 3 minutes a day (two short runs) | private (no URL at all) | 0 $ (free tier) |
| `restock`: screen + API | **Cloud Run service** `restock`, max 2 instances | managed | scale to zero | **public, behind a Google login (IAP)** | 0 $ (free tier) |
| `queue` (Redis) | **Pub/Sub** topic `orders` + push subscription to notify | managed | nothing to run | private | 0 $ (free tier) |
| `notify` | **Cloud Run service** `notify`, max 2 instances | managed | scale to zero | private (only Pub/Sub's service account may call it) | 0 $ (free tier) |
| `hub` (dashboard) | **Cloud Run service** `hub`, max 1 instance | managed | scale to zero | **public, behind a Google login (IAP)** | 0 $ (free tier) |
| `generator` | **not deployed**: in production the real order system and the warehouse software fill these tables | — | off | — | 0 $ |
| (images) | **Artifact Registry**, one repository, 5 images (1.43 GB uncompressed on our laptop) | managed | — | private | 0.09 $ |
| (passwords) | **Secret Manager**, 1 secret (the database password) | managed | — | private | 0 $ (free tier) |
| (logs, alerts) | **Cloud Logging + Monitoring** | managed | — | private | 0 $ (free tier; alerts are free until 1 Sep 2027) |
| (pages to the browsers) | data sent over the Internet | — | — | — | ≤ 0.12 $ (estimate) |
| **Total** | | | | | **118.53 $ ≈ 108.67 €** |

### Why managed, box by box

- **Postgres → Cloud SQL.** This is the box that must never fall: no Postgres means no order at all, not even the
  fallback. With high availability, Google keeps a standby copy in a second zone and switches to it on its own.
  - Running Postgres ourselves on a VM would be cheaper, but we would have to handle backups, upgrades and
    failover ourselves, at 19:55 on a Friday.
  - What we lose: a bit of control (Postgres extensions, settings).
- **The lake → Cloud Storage.** Our lake holds 4.4 MB (365 Parquet files, measured on 1 Dec). A MinIO server
  running all month to hold 4.4 MB makes no sense; a bucket costs nothing at rest.
- **The queue → Pub/Sub instead of Redis.** Redis is a server that must run all the time; Pub/Sub is paid per
  message, and we send 3 a day.
  - Bonus: a push subscription only removes a message once notify has answered "OK". This fixes our local weak
    spot, where notify takes the message off the queue before handling it, so a crash loses it.
- **The 18:30 and 20:00 clocks → Cloud Scheduler.** Today two loops inside our containers check the clock. In the
  cloud, a managed scheduler starts the jobs, and it retries if a job fails to start.
- **The services → Cloud Run.** It runs our existing Docker images as they are, at a per-second price, and can
  scale to zero.
  - Kubernetes (GKE) would cost a cluster that runs all month, for a product that works a few minutes a day.
  - The course says no Kubernetes.

### What changes in the code before moving (honest list)

The local design moves almost as it is, but six things must change:

1. **The 20:00 deadline becomes a job.** On Cloud Run, an idle service gets almost no CPU, so our deadline thread
   would not fire on time.
   - New entry point in the restock image, `publish_job.py`: start at 19:59, wait until 20:00:00, call the
     existing `publish_all()`, then push the outbox rows to Pub/Sub until none is left.
   - The 20:05 run is the safety net: thanks to the `store + day` key it sends nothing new, and it only flushes
     what is still in the outbox.
2. **The relay pushes to Pub/Sub instead of Redis.** We change the push call; the outbox table stays the same.
3. **notify receives Pub/Sub pushes and keeps its data in Postgres.**
   - It gets an HTTP route, `POST /pubsub`, instead of the `BRPOP` thread.
   - It keeps the keys it has already handled and the managers' messages in two Postgres tables, instead of a
     Redis set and its memory. A service that scales to zero forgets its memory.
   - The restock screen then reads the messages straight from Postgres: one arrow fewer.
4. **The pipeline reads and writes the lake with the Google Cloud Storage client** instead of the MinIO client.
   - This means changing three small functions in `dag.py` (`put_parquet`, `get_parquet`, the listing).
   - The pipeline's identity is enough to access the bucket, so there is no key to store or rotate.
5. **The files mounted from the repository are copied into the images:** `world/data/products.json` and
   `generator/config.yaml`.
6. **The hub calls restock with an identity token.** restock is behind IAP, so the hub's service account must be
   allowed through. To check when we deploy.

---

## 2. The network: public on one side, private on the other

```mermaid
flowchart LR
    subgraph internet["Internet"]
        M(["3 store managers"])
        T(["Team"])
    end
    subgraph public["Public: a Google login (IAP) in front"]
        R["Cloud Run: restock<br/>manager screen + API"]
        H["Cloud Run: hub<br/>dashboard"]
    end
    subgraph private["Private: only named service accounts may call"]
        S["Cloud Scheduler<br/>18:30 · 19:59 · 20:05"]
        P["Cloud Run job: pipeline"]
        J["Cloud Run job: publish"]
        PS[["Pub/Sub: orders"]]
        N["Cloud Run: notify"]
        GCS[("Cloud Storage: lake")]
        SQL[("Cloud SQL: Postgres, HA<br/>private IP")]
    end
    M -->|HTTPS + login| R
    T -->|HTTPS + login| H
    H -->|ID token| R
    S -->|starts| P
    S -->|starts| J
    P --> GCS
    P --> SQL
    J --> SQL
    J -->|publish| PS
    PS -->|push, OIDC token| N
    N --> SQL
    R --> SQL
```

### The front doors

There are two, and both are protected by **IAP** (Identity-Aware Proxy, Google's login page) set directly on the
Cloud Run service:

- **`restock`**: the manager screen. Only the three managers' Google accounts may pass.
- **`hub`**: the dashboard. Only the team's group may pass.

We need no load balancer, because IAP works directly on Cloud Run. IAP itself is free (IAP pricing page).

### The private side

- **No public URL at all:** the two jobs. Cloud Scheduler starts them through Google's API, with its own service
  account.
- **notify:** it has a URL, but Cloud Run refuses every call without the "invoker" role. Only the Pub/Sub
  subscription's service account has that role. Refused calls are not billed (Cloud Run pricing page).
- **Cloud SQL:** private IP only. The services and jobs reach it through Direct VPC egress. There is no public
  address on the database.
- **Cloud Storage:** only the pipeline's service account has access to the bucket.

### One service account per box, with the least rights

| Box | Its service account may… |
| --- | --- |
| `pipeline` | connect to Cloud SQL; read and write objects in the lake bucket |
| `publish` | connect to Cloud SQL; publish to the `orders` topic |
| `restock` | connect to Cloud SQL |
| `notify` | connect to Cloud SQL |
| `hub` | call `restock` |
| Pub/Sub subscription | call `notify` |
| Cloud Scheduler | run the two jobs |

The database password is in Secret Manager. Only the four accounts that connect to Cloud SQL may read it.

---

## 3. Scale to zero, cold starts

| Box | Sleeps when idle? | Who waits after a sleep, and is it OK? |
| --- | --- | --- |
| `restock` (screen) | yes | The first manager of the evening waits for the container to start. A few seconds, to be measured once deployed. Acceptable: there are 90 minutes between the forecast and the deadline. |
| `hub` (dashboard) | yes | The team waits a few seconds on the first view. Acceptable. |
| `notify` | yes | The first message of the evening arrives a few seconds later. It is not on the deadline path: the SLO is measured when the order reaches Pub/Sub. |
| `pipeline` job | yes (a job only exists while it runs) | Nobody: the forecast has until 20:00. |
| `publish` job | yes | **The deadline must not wait for a start-up.** So the job starts at **19:59** and waits inside until 20:00:00. Its start-up time is spent before the deadline, not after. |
| Cloud SQL | **no, always on** | It cannot scale to zero, and every box needs it. This is the bill. |

**Must one service stay on (minimum one instance)?** No. We moved the deadline from a service to a job, so no
service has to stay awake.

If the managers find the screen's first load too slow, we can keep one instance of `restock` warm all month.
Cloud Run prices an idle minimum instance at 0.0000025 $ per vCPU-second and 0.0000025 $ per GiB-second. For
1 vCPU and 0.5 GiB over 730 hours, that is **+9.86 $ a month**. The total becomes 128.39 $ (≈ 117.71 €), still well
inside the budget.

---

## 4. The cost

### How each line is computed

All prices are in USD, for europe-west9 (Paris), read on **1 Dec 2026**. One month = 730 hours, as on Google's
pricing pages. Exchange rate: **1 € = 1.0907 $**, the ECB reference rate of 1 Dec 2026.

| Line | Price read | Our usage | Per month |
| --- | --- | --- | --- |
| Cloud SQL, HA vCPU | 0.0958 $ / hour | 1 vCPU × 730 h | 69.93 $ |
| Cloud SQL, HA memory | 0.0162 $ / GiB-hour | 3.75 GiB × 730 h | 44.35 $ |
| Cloud SQL, HA SSD storage | 0.000540274 $ / GiB-hour | 10 GiB × 730 h | 3.94 $ |
| Cloud SQL, backups | 0.000127123 $ / GiB-hour | ≤ 1 GiB (the database is 30 MB, measured on 1 Dec) | ≤ 0.09 $ |
| Cloud Run, services and jobs | free tier: 180,000 vCPU-s a month for request-billed services; 240,000 vCPU-s a month for jobs | services busy ≈ 28,000 vCPU-s, jobs ≈ 7,400 vCPU-s (our estimate below) | 0 $ |
| Pub/Sub | first 10 GiB a month free, then 40 $ / TiB; minimum 1 KB per request | 3 orders a day ≈ 0.2 MB a month | 0 $ |
| Cloud Scheduler | 3 jobs a month free per billing account, then 0.10 $ per job | 3 jobs (18:30, 19:59, 20:05) | 0 $ |
| Cloud Storage | 0.000031507 $ / GiB-hour (≈ 0.023 $ / GiB-month); class A 0.005 $ and class B 0.0004 $ per 1,000 operations | 4.4 MB; about 15 operations per pipeline run (1 listing, 1 write, 13 reads) | < 0.01 $ |
| Artifact Registry | 0.5 GiB free, then 0.000136986 $ / GiB-hour | ≤ 1.43 GB of images | ≤ 0.09 $ |
| Secret Manager | 6 secret versions and 10,000 accesses free | 1 secret | 0 $ |
| Cloud Logging | first 50 GiB per project and month free | a few MB of logs | 0 $ |
| Monitoring alerting | 0.35 $ per metric in an alert policy, **from 1 Sep 2027** | 4 alerts | 0 $ now, 1.40 $ from Sep 2027 |
| Data sent to the browsers | 0.12 $ / GiB (worldwide destinations, Cloud Storage pricing page) | ≤ 1 GiB (our estimate below) | ≤ 0.12 $ |
| **Total** | | | **118.53 $ ≈ 108.67 €** |

### Our estimates

These are assumptions, not measurements:

- **The screens.** The managers keep their screen open about 2 hours each evening. While open, the screen asks for
  fresh data every 5 seconds, and the restock service is busy about 2 % of the time. That gives 3 managers × 2 h ×
  31 days × 2 % ≈ 13,400 vCPU-seconds of active time for restock. notify is about the same (the screen also reads
  the messages), and the hub adds about 800. In total, around 28,000 of the 180,000 free.
- **The jobs.** A job is billed at least one minute per run. The pipeline runs 1 minute a day (1,860 vCPU-s a
  month at 1 vCPU). The publish job runs about 2 minutes at 19:59 and 1 minute at 20:05 (5,580 vCPU-s). Total
  ≈ 7,400 of the 240,000 free.
- **The data sent to the browsers** is our guess: a few KB per refresh for the 3 managers, under 1 GiB a month.

### Does it fit in 300 €?

**Yes: about 109 € out of 300 €.** The biggest line is the high-availability Cloud SQL instance: 114.28 $ for the
instance, 118.31 $ with its disk and backups. That is **99.8 % of the bill.**

We do not spend the remaining ~190 € just because it is there.

If the budget were cut, here is what would go first and what we would lose:

| Change | Saving | What we lose |
| --- | --- | --- |
| Cloud SQL **without** HA (same 1 vCPU / 3.75 GiB, one zone) | −59.11 $ (118.31 → 59.20 $) | If the zone goes down, there is no automatic failover. A zone outage at 19:55 means no order. |
| Then the shared-core `db-g1-small` instead (1.7 GiB) | down to 31.61 $ with its disk | Shared-core machines are **not covered by the Cloud SQL SLA** (pricing page). |
| `db-f1-micro` (0.6 GiB) | down to 10.88 $ with its disk | Same, plus 0.6 GiB of memory for a database that we configure with 256 MB of `shared_buffers` locally. Only for a test environment. |

### Notes on the database

- We would set Cloud SQL's **maintenance window** outside 18:00–21:00, so that a Google update never restarts the
  database during the evening.
- Disk auto-increase would be on, **with a limit**: the database holds 30 MB today, and the limit stops a runaway
  table from growing the bill.

### What stops the bill, and what only warns

**These stop the bill:**
- **Maximum instances:** `restock` 2, `notify` 2, `hub` 1. Even a bug that loops on requests cannot start a
  hundred containers.
- **The jobs:** 1 task each, a 15-minute timeout, and no automatic retry for the pipeline (a failed data test does
  not fix itself). A job that hangs is killed after 15 minutes.
- **Cloud SQL has a fixed size:** it does not grow its CPU on its own.
- **Pub/Sub** has no message retention configured, so there is no storage line.

**This only warns:**
- **A budget of 300 €**, with e-mail alerts at 50 %, 90 % and 100 %.

**What we would not do:** automatically cut the billing when the budget is reached. It would also shut down Cloud
SQL, and with it the 20:00 order. A missed order costs more than one month over budget.

---

## 5. What we would watch

### The first numbers on the dashboard the day we go live

| Number | Where it comes from | The alert we would set |
| --- | --- | --- |
| Orders that reached Pub/Sub after 20:00, per store | `outbox.sent_at`, and the `publish` job's log line | fewer than 3 orders by 20:01, or more than 5 s after 20:00 → page the on-call (this is the SLO) |
| Status of the 18:30 pipeline run | `pipeline_runs`, and the job's exit status | not `success` by 19:30 → alert the data owner (30 minutes to fix it before the fallback) |
| Share of fallback orders | `published_orders.source` | a fallback 2 evenings in a row → alert. The manager is already told each time. |
| Cloud SQL up, CPU, disk | Cloud Monitoring | instance down, or disk above 80 % → page |
| The bill | the budget | 50 / 90 / 100 % of 300 € → e-mail |

### If the bill doubled

1. Open the billing report grouped by SKU, to find the line that moved.
2. The likely suspects, in order:
   - Cloud SQL resized or a second instance left running.
   - A Cloud Run service switched to "CPU always allocated", or given a minimum of instances. With 1 vCPU that
     alone is 49.93 $ a month at instance-based prices.
   - A log loop that fills Cloud Logging past the free 50 GiB.
3. The first action: put the setting back and check that the maximum instances are still in place. None of these
   touches the 20:00 order.

---

## Sources (all read on 1 Dec 2026)

| What | Page | What we took from it |
| --- | --- | --- |
| Cloud Run | https://cloud.google.com/run/pricing | europe-west9 is Tier 1. Request-based billing: active CPU 0.000024 $ / vCPU-s, memory 0.0000025 $ / GiB-s, idle minimum instance 0.0000025 $ / vCPU-s and / GiB-s, 2 million requests free. Instance-based and jobs: 0.000018 $ / vCPU-s, 0.000002 $ / GiB-s. Free tier as above. Jobs are billed at least one minute. |
| Cloud SQL | https://cloud.google.com/sql/pricing (region Paris (europe-west9) selected) | Enterprise edition: vCPU 0.0479 $ / h (HA 0.0958 $), memory 0.0081 $ / GiB-h (HA 0.0162 $). SSD 0.000270137 $ / GiB-h (HA 0.000540274 $). Backups 0.000127123 $ / GiB-h. db-f1-micro 0.0122 $ / h, db-g1-small 0.0406 $ / h. Shared-core machines are not covered by the SLA. |
| Cloud Storage | https://cloud.google.com/storage/pricing (Paris selected) | Standard regional 0.000031507 $ / GiB-h. Class A 0.005 $, class B 0.0004 $ per 1,000 operations. Data transfer to worldwide destinations 0.12 $ / GiB. |
| Pub/Sub | https://cloud.google.com/pubsub/pricing | 10 GiB a month free, then 40 $ / TiB; minimum 1 KB per request. |
| Cloud Scheduler | https://cloud.google.com/scheduler/pricing | 0.10 $ per job per 31 days; 3 jobs free per billing account. |
| IAP | https://cloud.google.com/iap/pricing | No charge for the features we use. |
| IAP on Cloud Run | https://cloud.google.com/run/docs/securing/identity-aware-proxy-cloud-run | IAP can be enabled directly on a Cloud Run service, without a load balancer. |
| Artifact Registry | https://cloud.google.com/artifact-registry/pricing | 0.5 GiB free, then 0.000136986 $ / GiB-h. |
| Secret Manager | https://cloud.google.com/secret-manager/pricing | 6 active versions and 10,000 accesses a month free. |
| Logging and Monitoring | https://cloud.google.com/stackdriver/pricing | Logging: 50 GiB per project and month free, then 0.50 $ / GiB. Alerting: 0.35 $ per metric reference, effective 1 Sep 2027. |
| Exchange rate | https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/eurofxref-graph-usd.en.html | 1 € = 1.0907 $ on 1 Dec 2026 |

The pages show USD. If Popote's billing account pays in euros, Google applies the euro prices of its SKU list,
which can differ a little from our conversion.
