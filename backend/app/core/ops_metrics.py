"""Operational metrics in the Prometheus text format (Stage 2, 5.1; ADR-223).

What is measured: requests by method, route template and status; request latency; requests in
flight; and the database connection pool.  Labels are bounded on purpose: the route is the
*template* (`/test-cases/{test_case_id}/history`), never the raw path, and an unknown path is
one shared `unmatched` label, so a scanner cannot grow the series without limit.  No tenant,
user or any other personal data is ever a label.

The API runs several uvicorn workers, and a scrape reaches only one of them.  When the
environment sets PROMETHEUS_MULTIPROC_DIR (the compose files do, to a tmpfs) the library keeps
each worker's numbers in files there and the endpoint adds them up, so every scrape reports the
whole service.  Without it (tests, a single dev process) the in-process registry is used.
"""

import os
import re
import secrets
from collections.abc import Callable

from fastapi import Request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)
from sqlalchemy.engine import Engine

from app.core.config import get_settings
from app.core.errors import NotFoundError, UnauthorizedError

METRICS_PATH = "/api/v1/ops/metrics"
UNMATCHED = "unmatched"

REQUESTS = Counter(
    "qtesthub_http_requests_total",
    "HTTP requests handled, by method, route template and status code.",
    ["method", "route", "status"],
)
DURATION = Histogram(
    "qtesthub_http_request_duration_seconds",
    "HTTP request latency in seconds, by method and route template.",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
IN_FLIGHT = Gauge(
    "qtesthub_http_requests_in_flight",
    "HTTP requests being handled right now, summed over the workers.",
    multiprocess_mode="livesum",
)
POOL_SIZE = Gauge(
    "qtesthub_db_pool_size",
    "Connections the database pool keeps open, summed over the workers.",
    multiprocess_mode="livesum",
)
POOL_CHECKED_OUT = Gauge(
    "qtesthub_db_pool_checked_out",
    "Database connections in use right now, summed over the workers.",
    multiprocess_mode="livesum",
)
POOL_OVERFLOW = Gauge(
    "qtesthub_db_pool_overflow",
    "Connections open beyond the pool size, summed over the workers.",
    multiprocess_mode="livesum",
)


def route_label(request: Request) -> str:
    """The matched route's template, or one shared label when no route matched."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else UNMATCHED


def observe_pool(engine: Engine) -> None:
    """Copies the pool's current numbers into the gauges (this worker's share)."""
    pool = engine.pool
    try:
        POOL_SIZE.set(pool.size())  # type: ignore[attr-defined]
        POOL_CHECKED_OUT.set(pool.checkedout())  # type: ignore[attr-defined]
        POOL_OVERFLOW.set(max(pool.overflow(), 0))  # type: ignore[attr-defined]
    except AttributeError:  # a pool type without these counters (not the one we configure)
        return


_GAUGE_FILE = re.compile(r"^gauge_\w+?_(\d+)\.db$")


def _pid_alive(pid: int) -> bool:
    # /proc exists in the Linux containers this runs in. Without it we cannot tell, so we
    # say "alive" and keep the file (never os.kill(pid, 0): on Windows signal 0 is Ctrl+C).
    return os.path.exists(f"/proc/{pid}") if os.path.isdir("/proc") else True


def prune_dead_workers(
    directory: str | None = None, is_alive: Callable[[int], bool] = _pid_alive
) -> list[str]:
    """Removes the gauge files of workers that no longer run; returns their names.

    A gauge is a snapshot, so a crashed worker's last value would otherwise be added to the
    live ones' for as long as the container stays up.  Counters and histograms are history and
    are left alone.  Called when a worker starts (which is also when uvicorn replaces a dead one).
    """
    directory = directory if directory is not None else os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if not directory or not os.path.isdir(directory):
        return []
    removed: list[str] = []
    for name in sorted(os.listdir(directory)):
        match = _GAUGE_FILE.match(name)
        if match and not is_alive(int(match.group(1))):
            os.remove(os.path.join(directory, name))
            removed.append(name)
    return removed


def render() -> tuple[bytes, str]:
    """The exposition body and its content type, summed over workers when configured so."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST


def require_metrics_token(request: Request) -> None:
    """Guard for the metrics endpoint: it does not exist until METRICS_TOKEN is set, then needs
    that token as a bearer credential (compared in constant time)."""
    expected = get_settings().metrics_token
    if not expected:
        raise NotFoundError()
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(supplied.strip(), expected):
        raise UnauthorizedError("Invalid metrics token")
