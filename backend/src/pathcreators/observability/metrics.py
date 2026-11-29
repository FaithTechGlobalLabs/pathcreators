"""Prometheus metrics for every PathCreators process (api, gateway, worker).

Metric names are a contract: the Grafana dashboards and alert rules in
``infra/helm/pathcreators/`` use them, and ``docs/engineering/observability.md`` lists them.
Rename one and the dashboards go blank, so add a new name instead.

Define metrics through the helpers here, not with ``prometheus_client`` directly:

* ``counter``, ``gauge`` and ``histogram`` enforce the ``pathcreators_`` prefix and are
  idempotent (importing a module twice, or building the app in many tests, returns the same
  object instead of raising "Duplicated timeseries");
* ``MetricsMiddleware`` records request rate, latency and errors for any ASGI app, labelled
  by route *template* so ids in paths never explode the series count;
* ``track_job`` times a background job and counts its outcome;
* ``catalog.py`` holds the gateway, provisioning and quota metrics later stories emit.

Metrics are served on their own port (``metrics_port``, 9100 in clusters), never on the
public one, so only Prometheus can read them (NetworkPolicy).
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from prometheus_client import REGISTRY, Counter, Gauge, Histogram, start_http_server
from prometheus_client.registry import CollectorRegistry
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PREFIX = "pathcreators_"
_NAME = re.compile(r"^pathcreators_[a-z][a-z0-9_]*$")
UNMATCHED_ROUTE = "<unmatched>"

# Latency buckets for HTTP handlers, in seconds: 5 ms up to a minute.
HTTP_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0)
# Background jobs run for seconds to many minutes (repo creation, provisioning).
JOB_BUCKETS = (0.1, 0.5, 1.0, 5.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0)

_lock = threading.Lock()
_metrics: dict[str, Counter | Gauge | Histogram] = {}


def _define[M: (Counter, Gauge, Histogram)](
    kind: type[M],
    name: str,
    documentation: str,
    labels: Sequence[str],
    registry: CollectorRegistry,
    **kwargs: Any,
) -> M:
    if not _NAME.match(name):
        raise ValueError(f"metric {name!r} must be snake_case and start with {PREFIX!r}")
    key = f"{id(registry)}:{name}"
    with _lock:
        existing = _metrics.get(key)
        if existing is not None:
            if not isinstance(existing, kind) or tuple(existing._labelnames) != tuple(labels):
                raise ValueError(f"metric {name!r} is already defined differently")
            return existing
        metric = kind(name, documentation, labelnames=tuple(labels), registry=registry, **kwargs)
        _metrics[key] = metric
        return metric


def counter(
    name: str,
    documentation: str,
    labels: Sequence[str] = (),
    *,
    registry: CollectorRegistry = REGISTRY,
) -> Counter:
    """A counter. Name it ``pathcreators_<thing>_total``."""
    if not name.endswith("_total"):
        raise ValueError(f"counter {name!r} must end in _total")
    # prometheus_client appends _total itself; register the base name.
    return _define(Counter, name.removesuffix("_total"), documentation, labels, registry)


def gauge(
    name: str,
    documentation: str,
    labels: Sequence[str] = (),
    *,
    registry: CollectorRegistry = REGISTRY,
) -> Gauge:
    return _define(Gauge, name, documentation, labels, registry)


def histogram(
    name: str,
    documentation: str,
    labels: Sequence[str] = (),
    *,
    buckets: Sequence[float] = HTTP_BUCKETS,
    registry: CollectorRegistry = REGISTRY,
) -> Histogram:
    """A histogram. Name it with its unit: ``pathcreators_<thing>_seconds``."""
    return _define(Histogram, name, documentation, labels, registry, buckets=tuple(buckets))


def declare(metric: Counter | Gauge, *label_sets: dict[str, str]) -> None:
    """Create these label combinations now, at 0.

    A counter series that first appears already at 1 has no increase for ``increase()`` or
    ``rate()`` to see, so the first failure would never alert. Declare every label set you
    know at start-up (job names, provisioning steps, outcomes)."""
    for labels in label_sets:
        metric.labels(**labels)


# --- HTTP ------------------------------------------------------------------------------


class HttpMetrics:
    """The three HTTP series every process exposes, labelled with ``component`` (api,
    gateway, …). Not ``service``: Prometheus sets that from the Kubernetes Service."""

    def __init__(self, registry: CollectorRegistry = REGISTRY) -> None:
        self.requests = counter(
            "pathcreators_http_requests_total",
            "HTTP requests handled, by route template and status code.",
            ("component", "method", "route", "status"),
            registry=registry,
        )
        self.duration = histogram(
            "pathcreators_http_request_duration_seconds",
            "Time to handle an HTTP request (until the response is complete).",
            ("component", "method", "route"),
            registry=registry,
        )
        self.in_flight = gauge(
            "pathcreators_http_requests_in_flight",
            "HTTP requests being handled right now.",
            ("component",),
            registry=registry,
        )


def route_template(scope: Scope) -> str:
    """The matched route's path template (``/api/events/{event_id}``), never the raw path."""
    route = scope.get("route")
    path = getattr(route, "path_format", None) or getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return UNMATCHED_ROUTE


class MetricsMiddleware:
    """ASGI middleware: rate, errors and latency per route for one component.

    Unmatched paths (scanners, typos) share one ``<unmatched>`` label. An exception that
    escapes the app counts as a 500, then propagates unchanged.
    """

    def __init__(
        self, app: ASGIApp, *, component: str, registry: CollectorRegistry = REGISTRY
    ) -> None:
        self.app = app
        self.component = component
        self.metrics = HttpMetrics(registry)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status = 500
        started = time.perf_counter()
        in_flight = self.metrics.in_flight.labels(self.component)
        in_flight.inc()

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            in_flight.dec()
            method = scope.get("method", "GET")
            route = route_template(scope)
            self.metrics.requests.labels(self.component, method, route, str(status)).inc()
            self.metrics.duration.labels(self.component, method, route).observe(
                time.perf_counter() - started
            )


# --- Background jobs -------------------------------------------------------------------


class JobMetrics:
    """Job series. The label is ``job_name``: Prometheus owns ``job`` (the scrape job), so a
    ``job`` label would be renamed ``exported_job`` and break every query."""

    def __init__(self, registry: CollectorRegistry = REGISTRY) -> None:
        self.runs = counter(
            "pathcreators_job_runs_total",
            "Background job runs, by job and outcome (succeeded, failed).",
            ("job_name", "outcome"),
            registry=registry,
        )
        self.duration = histogram(
            "pathcreators_job_duration_seconds",
            "How long a background job run took.",
            ("job_name",),
            buckets=JOB_BUCKETS,
            registry=registry,
        )
        self.last_success = gauge(
            "pathcreators_job_last_success_timestamp_seconds",
            "Unix time of the job's last successful run.",
            ("job_name",),
            registry=registry,
        )
        self.queue_depth = gauge(
            "pathcreators_job_queue_depth",
            "Jobs waiting in a queue (set by the job runner).",
            ("queue",),
            registry=registry,
        )


def declare_jobs(*jobs: str, registry: CollectorRegistry = REGISTRY) -> None:
    """Zero the run counters of every known job at start-up (see ``declare``). The worker
    (E05.S3) calls this with its registered job names before taking work."""
    metrics = JobMetrics(registry)
    declare(
        metrics.runs,
        *({"job_name": j, "outcome": o} for j in jobs for o in ("succeeded", "failed")),
    )


@contextmanager
def track_job(job: str, *, registry: CollectorRegistry = REGISTRY) -> Iterator[None]:
    """Time a job run and count its outcome. Works in sync and async code::

    with track_job("create_team_repo"):
        await create_repo(team)
    """
    metrics = JobMetrics(registry)
    declare_jobs(job, registry=registry)
    started = time.perf_counter()
    try:
        yield
    except BaseException:
        metrics.runs.labels(job, "failed").inc()
        raise
    else:
        metrics.runs.labels(job, "succeeded").inc()
        metrics.last_success.labels(job).set_to_current_time()
    finally:
        metrics.duration.labels(job).observe(time.perf_counter() - started)


# --- Serving ---------------------------------------------------------------------------

_server_started: set[int] = set()


def start_metrics_server(port: int, addr: str = "0.0.0.0") -> bool:  # noqa: S104
    """Serve ``/metrics`` on ``port`` in a background thread, once per process.

    Binds all interfaces because Prometheus scrapes the pod IP; the NetworkPolicy admits
    only the monitoring namespace to this port. Returns False if it was already running.
    """
    with _lock:
        if port in _server_started:
            return False
        start_http_server(port, addr=addr)
        _server_started.add(port)
        return True
