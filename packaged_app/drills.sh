#!/usr/bin/env bash
# The failure drills, run on the real product with the real 20:00 scheduler (PUBLISH_AT is set to a minute a
# moment ahead instead of waiting for 20:00). Each drill starts from a fresh stack (down -v, up --wait).
#
#   ./drills.sh normal          nothing breaks: the model's order leaves at the deadline
#   ./drills.sh late            drill 1: the pipeline is still running at the deadline
#   ./drills.sh missing-sales   drill 2: yesterday's sales did not arrive (freshness test)
#   ./drills.sh lake-down       drill 3: the forecast cannot run (lake/MinIO down; the forecast is a DAG step)
#
# Prints: which order left (model or fallback), when (seconds after the deadline, in the queue), what the store
# manager received, and how long it took to come back to a successful pipeline run.
set -euo pipefail
cd "$(dirname "$0")"

DAY=2026-11-07                     # the delivery day of the world's "today" (Fri 2026-11-06)
LEAD_MIN=${LEAD_MIN:-2}            # the deadline is set this many minutes ahead

q()   { docker compose exec -T db psql -U popote -d popote -Atc "$1"; }
now() { date +%H:%M:%S; }
plus_min() { date -v+"$1"M +%H:%M 2>/dev/null || date -d "+$1 min" +%H:%M; }
epoch() { date +%s; }

fresh() {
  echo "[$(now)] fresh stack (down -v, up --build --wait)"
  docker compose down -v >/dev/null 2>&1
  docker compose up -d --build --wait >/dev/null 2>&1
  until docker compose logs pipeline 2>/dev/null | grep -qE "RUN 1 (OK|FAILED)"; do sleep 1; done
  echo "[$(now)] ready: $(docker compose logs --no-log-prefix pipeline | grep -E 'RUN 1 ' | cut -c25-90)"
}

set_deadline() {
  DEADLINE=$(plus_min "$LEAD_MIN")
  PUBLISH_AT=$DEADLINE docker compose up -d --wait --no-deps restock >/dev/null 2>&1
  echo "[$(now)] restock deadline set to $DEADLINE (stands for 20:00)"
}

wait_published() {
  until [ "$(q "SELECT count(*) FROM published_orders WHERE day = '$DAY'")" = "3" ]; do sleep 1; done
  sleep 2                                                       # let the relay and notify finish
}

report() {
  local today; today=$(date +%F)
  echo "--- orders sent for $DAY (seconds after the deadline $DEADLINE)"
  q "SELECT p.store_id, p.source,
            round(extract(epoch FROM p.published_at - ((date '$today' + time '$DEADLINE') AT TIME ZONE 'Europe/Paris'))::numeric, 2) AS published_s,
            round(extract(epoch FROM o.sent_at - ((date '$today' + time '$DEADLINE') AT TIME ZONE 'Europe/Paris'))::numeric, 2) AS in_queue_s,
            (SELECT string_agg(l->>'category' || '=' || (l->>'quantity'), ' ') FROM jsonb_array_elements(p.lines) l) AS lines,
            left(p.reason, 110) AS reason
     FROM published_orders p JOIN outbox o ON o.key = p.store_id || ':' || p.day
     WHERE p.day = '$DAY' ORDER BY 1" | column -t -s '|'
  echo "--- what the store managers received (notify)"
  docker compose logs --no-log-prefix notify | grep -E -- "-> manager" | cut -c1-230
  echo "--- pipeline runs"
  q "SELECT run_id, trigger, status, coalesce(failed_step, '-'), to_char(started_at AT TIME ZONE 'Europe/Paris', 'HH24:MI:SS'),
            coalesce(round(extract(epoch FROM finished_at - started_at)::numeric, 2)::text, 'running')
     FROM pipeline_runs ORDER BY run_id" | column -t -s '|'
}

recover() {   # $1 = start epoch of the incident's fix; reruns the DAG and times the way back to a successful run
  local t0=$1
  if docker compose exec -T pipeline python dag.py >/dev/null 2>&1; then
    echo "--- back to normal: a pipeline run succeeds $(( $(epoch) - t0 )) s after the fix started"
  else
    echo "--- NOT back to normal: the rerun failed"; return 1
  fi
}

case "${1:-}" in
  normal)
    fresh; set_deadline; wait_published; report ;;
  late)
    fresh; set_deadline
    echo "[$(now)] a slow run starts (it withdraws the 'ready' orders, then needs $((LEAD_MIN * 60 + 60)) s)"
    docker compose exec -d pipeline python dag.py --delay-s $((LEAD_MIN * 60 + 60))
    wait_published; report
    t0=$(epoch)
    echo "[$(now)] waiting for the late run to finish (no action: it was only slow)"
    until [ "$(q "SELECT count(*) FROM pipeline_runs WHERE status = 'running'")" = "0" ]; do sleep 1; done
    echo "--- back to normal: the late run finished $(( $(epoch) - t0 )) s after the deadline's publish;"
    echo "    its order was NOT sent (the day's order already left): $(q "SELECT count(*) FROM published_orders WHERE day='$DAY' AND source='model'") model orders sent" ;;
  missing-sales)
    fresh
    echo "[$(now)] yesterday's sales (2026-11-05) are deleted: $(q "DELETE FROM order_lines WHERE day = '2026-11-05'")"
    set_deadline
    echo "[$(now)] the 18:30 run starts"; docker compose exec -T pipeline python dag.py | grep -E "RUN" | cut -c25-200 || true
    wait_published; report
    t0=$(epoch); echo "[$(now)] fix: the sales arrive (the generator reloads them), then the DAG is rerun"
    docker compose run --rm generator >/dev/null 2>&1
    recover "$t0" ;;
  lake-down)
    fresh
    docker compose stop minio >/dev/null 2>&1; echo "[$(now)] the lake (MinIO) is stopped"
    set_deadline
    echo "[$(now)] the 18:30 run starts"; docker compose exec -T pipeline python dag.py | grep -E "attempt|RUN" | cut -c25-200 || true
    wait_published; report
    t0=$(epoch); echo "[$(now)] fix: MinIO is started again, then the DAG is rerun"
    docker compose start minio >/dev/null 2>&1
    recover "$t0" ;;
  *)
    sed -n '2,13p' "$0"; exit 1 ;;
esac
docker compose up -d --wait --no-deps restock >/dev/null 2>&1   # back to the real 20:00 deadline
echo "[$(now)] restock deadline back to 20:00"
