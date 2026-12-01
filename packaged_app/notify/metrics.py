"""Metrics and logs of a Popote service: what GET /metrics returns (CONTRACTS.md, section 1).

Copy this file into any new service, then:
    from metrics import log, metrics
    metrics.record(12.5, ok=True, cache_hit=False, recent={"customer_id": "C-0042", "ms": 12.5})
    log("something happened")               # printed AND kept for the System panel's log tail
    return metrics.snapshot(deps=[...])     # in GET /metrics
Latencies (p50, p95) are over the last 60 seconds, so the System panel sees a change within a minute.
"""
import os
import threading
import time
from collections import deque

WINDOW_S = 60


def percentile(values, pct):
    """The value below which pct% of the values are (nearest rank, no interpolation)."""
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * pct // 100) - 1)]


class Metrics:
    def __init__(self, service, max_logs=20, max_recent=30):
        self.service = service
        self.started = time.time()
        self.lock = threading.Lock()
        self.requests = 0
        self.errors = 0
        self.window = deque(maxlen=20000)   # (time, ms, ok, cache_hit)
        self.logs = deque(maxlen=max_logs)
        self.recent = deque(maxlen=max_recent)

    def record(self, ms, ok=True, cache_hit=None, recent=None):
        with self.lock:
            self.requests += 1
            self.errors += not ok
            self.window.append((time.time(), ms, ok, cache_hit))
            if recent is not None:
                self.recent.append({"at": time.strftime("%H:%M:%S"), **recent})

    def log(self, message):
        line = f"{time.strftime('%H:%M:%S')} {message}"
        print(line + "\n", end="", flush=True)   # one write per line: threads don't mix their lines
        with self.lock:
            self.logs.append(line)

    def snapshot(self, **extra):
        since = time.time() - WINDOW_S
        with self.lock:
            last = [w for w in self.window if w[0] >= since]
            out = {"service": self.service, "uptime_s": round(time.time() - self.started),
                   "window_s": WINDOW_S, "requests": self.requests, "errors": self.errors,
                   "requests_last_window": len(last), "logs": list(self.logs), "recent": list(self.recent)}
        times = [w[1] for w in last]
        out["p50_ms"] = round(percentile(times, 50), 1) if times else None
        out["p95_ms"] = round(percentile(times, 95), 1) if times else None
        hits = [w[3] for w in last if w[3] is not None]
        out["cache_hit_rate"] = round(sum(hits) / len(hits), 3) if hits else None
        out.update(extra)
        return out


metrics = Metrics(os.environ.get("SERVICE_NAME", "service"))


def log(message):
    metrics.log(message)
