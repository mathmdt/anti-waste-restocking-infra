"""The 18:30 DAG. Each step starts only if the previous one succeeded.

  1 ingest      Postgres (order_lines + daily_stock) -> lake (MinIO, one Parquet file per day)
  2 data tests  freshness (yesterday's sales arrived), volume, values      -> a failure STOPS the run
  3 forecast    per store x category: the last 8 same weekdays, read from the lake
  4 newsvendor  order the demand quantile at Cu / (Cu + Co)
  5 sanity      a quantity above 3 x the usual is blocked                  -> a failure STOPS the run
  6 write       suggested_orders for tomorrow, status 'ready' (one transaction)

Infrastructure errors (database, lake) are retried with backoff (RETRIES times), then the run stops. A failed test
is never retried. Every run is a row of pipeline_runs (status, failed step, message, duration): when a run stops,
no 'ready' order exists and restock sends the fallback at 20:00.

The business day: the world's data ends on Thu 2026-11-05, its "today" is Fri 2026-11-06 (BUSINESS_DAY). The run
of that evening forecasts Saturday 2026-11-07 from the sales up to yesterday.

  python dag.py                          run once now (manual trigger, for the demo)
  python dag.py --spike S1:bread         demo of the sanity test: multiply one forecast by 5
  python dag.py --delay-s 120            demo of a late pipeline: wait before writing
  python dag.py --schedule               the container's loop: run at RUN_AT (18:30) every day (and at start)
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import logging
import os
import sys
import time

import pandas as pd
import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
import yaml
from minio import Minio
from minio.error import S3Error

from data_tests import CATS, STORES, DataTestFailed, test_freshness, test_sanity, test_values, test_volume
from fallback import fallback_quantity
from newsvendor import critical_ratio, order_quantity, unit_costs

log = logging.getLogger("dag")

DB = os.environ.get("DATABASE_URL", "postgresql://popote:popote-local-only@localhost:5432/popote")
BUSINESS_DAY = dt.date.fromisoformat(os.environ.get("BUSINESS_DAY", "2026-11-06"))
CONFIG = os.environ.get("CONFIG", "/config/config.yaml")             # the generator's config: one source of truth
PRODUCTS = os.environ.get("PRODUCTS", "/world/data/products.json")
BUCKET = os.environ.get("LAKE_BUCKET", "lake")
RETRIES = int(os.environ.get("RETRIES", "2"))
RETRY_WAIT_S = float(os.environ.get("RETRY_WAIT_S", "2"))
RUN_AT = os.environ.get("RUN_AT", "18:30")
HISTORY_WEEKS = 8


STEP_NEEDS = {"start": "the database", "ingest": "the database or the lake (MinIO)", "tests": "the lake (MinIO)",
              "forecast": "the lake (MinIO)", "write": "the database"}     # said to the manager in plain words


class StepFailed(Exception):
    def __init__(self, step: str, message: str):
        super().__init__(message)
        self.step = step


_LAKE: Minio | None = None


def lake() -> Minio:
    """One client per process (the same library as the course's churn service)."""
    global _LAKE
    if _LAKE is None:
        _LAKE = Minio(os.environ.get("MINIO_ENDPOINT", "minio:9000"),
                      access_key=os.environ.get("MINIO_ROOT_USER", "popote"),
                      secret_key=os.environ.get("MINIO_ROOT_PASSWORD", "popote-local-only"), secure=False)
    return _LAKE


def run_step(name: str, fn, *args):
    """Retry infrastructure errors with backoff; a failed test stops at once."""
    for attempt in range(RETRIES + 1):
        t0 = time.monotonic()
        try:
            out = fn(*args)
            log.info("step %-10s ok in %.2f s", name, time.monotonic() - t0)
            return out
        except DataTestFailed as e:
            raise StepFailed(name, str(e)) from e
        except Exception as e:                                    # noqa: BLE001 - infra error: retry, then stop
            log.warning("step %s attempt %d/%d failed: %s", name, attempt + 1, RETRIES + 1, e)
            if attempt == RETRIES:
                log.error("step %s gave up: %s", name, e)          # the technical detail stays in the logs
                raise StepFailed(name, f"{STEP_NEEDS.get(name, 'a dependency')} did not answer after "
                                       f"{RETRIES + 1} attempts ({type(e).__name__})") from e
            time.sleep(RETRY_WAIT_S * 2 ** attempt)


# ---------------------------------------------------------------------------------------------------------------
def partition(day: dt.date) -> str:
    return f"sales/day={day.isoformat()}.parquet"                    # object name in the bucket


def put_parquet(df: pd.DataFrame, name: str) -> None:
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), buf)
    lake().put_object(BUCKET, name, io.BytesIO(buf.getvalue()), len(buf.getvalue()),
                      content_type="application/vnd.apache.parquet")


def get_parquet(name: str) -> pd.DataFrame | None:
    try:
        resp = lake().get_object(BUCKET, name)
    except S3Error as e:
        if e.code == "NoSuchKey":
            return None
        raise
    try:
        return pq.read_table(io.BytesIO(resp.read())).to_pandas()
    finally:
        resp.close()
        resp.release_conn()


def ingest(yesterday: dt.date) -> dict:
    """Backfill the days missing in the lake, and always rewrite yesterday (late data may have arrived)."""
    if not lake().bucket_exists(BUCKET):
        lake().make_bucket(BUCKET)
    have = {o.object_name[len("sales/day="):][:10] for o in lake().list_objects(BUCKET, prefix="sales/")}
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("SELECT min(day) FROM daily_stock")
        first = cur.fetchone()[0]
        if first is None:
            raise RuntimeError("daily_stock is empty: has the generator run?")
        days = [first + dt.timedelta(days=i) for i in range((yesterday - first).days + 1)]
        todo = [d for d in days if d.isoformat() not in have or d == yesterday]
        cur.execute("""
            SELECT s.store_id, s.day, s.category, COALESCE(l.sold, 0) AS sold, s.missing,
                   COALESCE(l.n_lines, 0) AS n_lines
            FROM daily_stock s
            LEFT JOIN (SELECT store_id, day, category, sum(qty) AS sold, count(*) AS n_lines
                       FROM order_lines WHERE day = ANY(%s) GROUP BY 1, 2, 3) l USING (store_id, day, category)
            WHERE s.day = ANY(%s)""", (todo, todo))
        df = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    df[["sold", "missing", "n_lines"]] = df[["sold", "missing", "n_lines"]].astype(int)
    df["demand"] = df["sold"] + df["missing"]
    for d in todo:
        part = df[df.day == d].sort_values(["store_id", "category"])
        put_parquet(part, partition(d))
    return {"written": len(todo), "in_lake": len(have | {d.isoformat() for d in todo})}


def read_days(days: list[dt.date]) -> pd.DataFrame:
    cols = ["store_id", "day", "category", "sold", "missing", "n_lines", "demand"]
    frames = [f for f in (get_parquet(partition(d)) for d in days) if f is not None]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=cols)


def tests(yesterday: dt.date) -> None:
    y = read_days([yesterday])
    test_values(y)
    test_freshness(y, yesterday)
    same_wd = read_days([yesterday - dt.timedelta(weeks=k) for k in range(1, 5)])
    usual = same_wd.groupby("store_id")["sold"].sum() / 4
    test_volume(y, usual)


def forecast_and_order(delivery_day: dt.date, spike: str | None) -> list[tuple]:
    with open(CONFIG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    with open(PRODUCTS, encoding="utf-8") as f:
        products = pd.DataFrame(json.load(f)["products"])
    to_ours = {p["catalogue_category"]: c for c, p in cfg["categories"].items()}
    price = products.assign(c=products["category"].map(to_ours)).dropna(subset=["c"]).groupby("c")["price_eur"].mean()

    hist_days = [delivery_day - dt.timedelta(weeks=k) for k in range(HISTORY_WEEKS, 0, -1)]   # oldest first
    hist = read_days(hist_days)
    rows = []
    for store in STORES:
        for cat in CATS:
            h = hist[(hist.store_id == store) & (hist.category == cat)].sort_values("day")["demand"].tolist()
            if len(h) < HISTORY_WEEKS:
                raise RuntimeError(f"forecast: only {len(h)} of {HISTORY_WEEKS} same weekdays in the lake for "
                                   f"{store}/{cat}")
            ratio = critical_ratio(*unit_costs(round(float(price[cat]), 2), cfg["gross_margin"],
                                               cfg["stockout_penalty_eur"]))
            q = order_quantity(h, ratio)
            if spike == f"{store}:{cat}":
                q *= 5
                log.warning("demo: forecast for %s/%s multiplied by 5 (--spike)", store, cat)
            usual = sum(h[-4:]) / 4
            assert fallback_quantity(h) == -(-sum(h[-4:]) // 4)             # same 'usual' as the fallback
            rows.append((store, delivery_day, cat, int(q), round(usual, 1), round(ratio, 3)))
    return rows


def sanity(rows: list[tuple]) -> None:
    for store, _day, cat, q, usual, _r in rows:
        test_sanity(q, usual, f"{store}/{cat}")


def write_ready(rows: list[tuple], run_id: int) -> None:
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM suggested_orders WHERE day = %s", (rows[0][1],))
        cur.executemany("""INSERT INTO suggested_orders (store_id, day, category, quantity, usual, critical_ratio,
                                                         status, run_id)
                           VALUES (%s, %s, %s, %s, %s, %s, 'ready', %s)""", [r + (run_id,) for r in rows])


# ---------------------------------------------------------------------------------------------------------------
def start_run(business_day: dt.date, trigger: str) -> int:
    """Record the run AND withdraw the previous 'ready' orders for the same delivery day, in one transaction:
    from now on only THIS run can make them 'ready' again. A late or failed run therefore means the fallback."""
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO pipeline_runs (business_day, trigger) VALUES (%s, %s) RETURNING run_id",
                    (business_day, trigger))
        run_id = cur.fetchone()[0]
        cur.execute("DELETE FROM suggested_orders WHERE day = %s", (business_day + dt.timedelta(days=1),))
        return run_id


def end_run(run_id: int, status: str, step: str | None = None, message: str | None = None) -> None:
    try:
        with psycopg.connect(DB) as conn, conn.cursor() as cur:
            cur.execute("""UPDATE pipeline_runs SET finished_at = now(), status = %s, failed_step = %s, message = %s
                           WHERE run_id = %s""", (status, step, message, run_id))
    except Exception as e:                                        # noqa: BLE001 - the database itself is down
        log.error("could not record the end of run %s: %s", run_id, e)


def run(business_day: dt.date, trigger: str, spike: str | None = None, delay_s: float = 0) -> bool:
    yesterday, delivery_day = business_day - dt.timedelta(days=1), business_day + dt.timedelta(days=1)
    t0 = time.monotonic()
    try:
        run_id = run_step("start", start_run, business_day, trigger)
    except StepFailed as e:
        log.error("RUN NOT STARTED: %s -> restock will send the fallback at 20:00", e)
        return False
    log.info("run %d (%s): business day %s, sales up to %s, orders for %s", run_id, trigger, business_day,
             yesterday, delivery_day)
    try:
        info = run_step("ingest", ingest, yesterday)
        log.info("lake: %d day files written, %d in the lake", info["written"], info["in_lake"])
        run_step("tests", tests, yesterday)
        rows = run_step("forecast", forecast_and_order, delivery_day, spike)
        run_step("sanity", sanity, rows)
        if delay_s:
            log.warning("demo: waiting %.0f s before writing (--delay-s)", delay_s)
            time.sleep(delay_s)
        run_step("write", write_ready, rows, run_id)
    except StepFailed as e:
        end_run(run_id, "failed", e.step, str(e))
        log.error("RUN %d FAILED at step '%s': %s -> no 'ready' order for %s; restock will send the fallback at "
                  "20:00 and notify the manager (%.1f s)", run_id, e.step, e, delivery_day, time.monotonic() - t0)
        return False
    end_run(run_id, "success")
    log.info("RUN %d OK: %d orders 'ready' for %s in %.1f s: %s", run_id, len(rows), delivery_day,
             time.monotonic() - t0, ", ".join(f"{s}/{c}={q}" for s, _d, c, q, _u, _r in rows))
    return True


def schedule() -> None:
    """The container's loop: one run at start (RUN_ON_START), then one at RUN_AT every day (container time)."""
    if os.environ.get("RUN_ON_START", "1") == "1":
        run(BUSINESS_DAY, "start")
    last = None
    while True:
        now = dt.datetime.now()
        if now.strftime("%H:%M") == RUN_AT and last != now.date():
            last = now.date()
            run(BUSINESS_DAY, "schedule")
        time.sleep(20)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        stream=sys.stdout)
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", type=dt.date.fromisoformat, default=BUSINESS_DAY, help="business day (evening of run)")
    ap.add_argument("--schedule", action="store_true")
    ap.add_argument("--spike", help="demo: STORE:CATEGORY whose forecast is multiplied by 5")
    ap.add_argument("--delay-s", type=float, default=0, help="demo: wait before writing the orders")
    a = ap.parse_args()
    if a.schedule:
        schedule()
        return 0
    return 0 if run(a.day, "manual", a.spike, a.delay_s) else 1


if __name__ == "__main__":
    sys.exit(main())
