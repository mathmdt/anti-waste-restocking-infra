"""The 18:30 DAG. Each step starts only if the previous one succeeded; a failed step is retried twice,
then the run stops and restock will send the fallback at 20:00.

  1 ingest -> 2 data tests -> 3 forecast -> 4 newsvendor -> 5 sanity test -> write suggested_orders (ready)

Run once:   python dag.py --date 2026-12-01
In compose: a scheduler (cron in the container, or the lab's pipeline runner) starts it at 18:30.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import time

log = logging.getLogger("dag")


def run_step(name, fn, *args, retries: int = 2, wait_s: int = 10):
    for attempt in range(retries + 1):
        try:
            log.info("step %s, attempt %d", name, attempt + 1)
            return fn(*args)
        except Exception:
            log.exception("step %s failed", name)
            if attempt == retries:
                raise
            time.sleep(wait_s * (2 ** attempt))   # backoff (S4)


# --- steps: TODO, each reads/writes Postgres or the lake -------------------------------------------
def ingest(day: dt.date):
    """Copy today's sales (store x day x category) from Postgres to the lake as Parquet."""
    raise NotImplementedError


def tests(day: dt.date):
    """data_tests.test_freshness / test_volume / test_values on today's sales."""
    raise NotImplementedError


def forecast_and_order(day: dt.date):
    """For each store x category: last 8 same weekdays -> newsvendor.order_quantity at the critical ratio,
    then data_tests.test_sanity. Returns the rows of suggested_orders."""
    raise NotImplementedError


def write_ready(rows):
    """INSERT INTO suggested_orders (store, day, category, qty, source='model', status='ready')."""
    raise NotImplementedError


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    day = ap.parse_args().date
    run_step("ingest", ingest, day)
    run_step("tests", tests, day)
    rows = run_step("forecast_and_order", forecast_and_order, day)
    run_step("write_ready", write_ready, rows)
    log.info("orders for %s are ready", day + dt.timedelta(days=1))


if __name__ == "__main__":
    main()
