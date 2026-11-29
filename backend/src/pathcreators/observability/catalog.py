"""Metrics that later stories emit, defined now so names, labels, dashboards and alerts agree.

Nothing calls these yet. The gateway dashboard's panels and the OPS-04 alert rules already
query these names (``infra/helm/pathcreators/dashboards/gateway.json`` and
``files/alerts/ops.yaml``), so a story that implements the feature only has to call, e.g.::

    from pathcreators.observability.catalog import gateway_metrics

    gw = gateway_metrics()
    gw.requests.labels(gateway="ai", route="/v1/messages", status_class="2xx").inc()

Declare the label values you know at start-up (``declare``, ``declare_steps``) so a
counter's first increment is visible to ``increase()``; otherwise the first failure never
alerts.

Each function creates its metrics on first call, so a process exports only what it uses.
Keep label values bounded: no user ids, token ids or free text. ``team`` is bounded by the
event size (D-04).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from prometheus_client import Counter, Gauge, Histogram

from pathcreators.observability.metrics import counter, declare, gauge, histogram

# Time to first streamed token: the NFR-06 budget is 100 ms over a direct connection.
TTFT_BUCKETS = (0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0)


@dataclass(frozen=True)
class GatewayMetrics:
    """E06 (AI gateway) and E12 (design gateway). ``gateway`` is ``ai`` or ``design``."""

    requests: Counter
    """pathcreators_gateway_requests_total{gateway, route, status_class}: status_class is
    2xx, 4xx, 5xx, or ``denied`` for access-check refusals (quota, window, revoked token)."""
    duration: Histogram
    """pathcreators_gateway_request_duration_seconds{gateway, route}: whole request,
    including the full streamed response."""
    time_to_first_token: Histogram
    """pathcreators_gateway_time_to_first_token_seconds{gateway}: request in to first byte
    out (NFR-06)."""
    active_streams: Gauge
    """pathcreators_gateway_active_streams{gateway}: open streaming responses."""
    upstream_requests: Counter
    """pathcreators_gateway_upstream_requests_total{gateway, upstream, outcome}: outcome is
    ok, error or throttled."""
    upstream_errors: Counter
    """pathcreators_gateway_upstream_errors_total{gateway, upstream, reason}: reason is
    timeout, connect, 5xx, 429 or invalid_response."""
    upstream_capacity_used: Gauge
    """pathcreators_gateway_upstream_capacity_used_ratio{upstream}: 0..1 of the upstream
    account's rate or concurrency limit in use (OPS-04: near its limit)."""
    tokens: Counter
    """pathcreators_gateway_tokens_total{gateway, model, direction}: direction is input or
    output."""


@cache
def gateway_metrics() -> GatewayMetrics:
    return GatewayMetrics(
        requests=counter(
            "pathcreators_gateway_requests_total",
            "Gateway requests by route and status class (denied = refused by the access check).",
            ("gateway", "route", "status_class"),
        ),
        duration=histogram(
            "pathcreators_gateway_request_duration_seconds",
            "Gateway request time, including the whole streamed response.",
            ("gateway", "route"),
            buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 900),
        ),
        time_to_first_token=histogram(
            "pathcreators_gateway_time_to_first_token_seconds",
            "Time from request to the first streamed byte (NFR-06).",
            ("gateway",),
            buckets=TTFT_BUCKETS,
        ),
        active_streams=gauge(
            "pathcreators_gateway_active_streams",
            "Streaming responses open right now.",
            ("gateway",),
        ),
        upstream_requests=counter(
            "pathcreators_gateway_upstream_requests_total",
            "Requests sent upstream (Claude, Mobbin), by outcome.",
            ("gateway", "upstream", "outcome"),
        ),
        upstream_errors=counter(
            "pathcreators_gateway_upstream_errors_total",
            "Upstream failures by reason.",
            ("gateway", "upstream", "reason"),
        ),
        upstream_capacity_used=gauge(
            "pathcreators_gateway_upstream_capacity_used_ratio",
            "Share (0-1) of an upstream account's limit in use.",
            ("upstream",),
        ),
        tokens=counter(
            "pathcreators_gateway_tokens_total",
            "Model tokens through the AI gateway.",
            ("gateway", "model", "direction"),
        ),
    )


@dataclass(frozen=True)
class QuotaMetrics:
    """E06 (AI cost quota) and E12/E13 (design requests, spend caps)."""

    used: Gauge
    """pathcreators_team_quota_used_ratio{event, team, quota}: 0..1 (or above, when a cap
    is overrun) of a team's quota used. quota is ai_cost or design_requests. OPS-04 alerts
    at 0.8 and 1.0."""


@cache
def quota_metrics() -> QuotaMetrics:
    return QuotaMetrics(
        used=gauge(
            "pathcreators_team_quota_used_ratio",
            "Share of a team's quota or spend cap used (1.0 = exhausted).",
            ("event", "team", "quota"),
        )
    )


@dataclass(frozen=True)
class ProvisioningMetrics:
    """E05/E07 (repos, namespaces, databases for each team)."""

    runs: Counter
    """pathcreators_provisioning_runs_total{step, outcome}: outcome is succeeded, retried or
    failed (failed = gave up after the retries, PROV-02)."""
    failures: Counter
    """pathcreators_provisioning_failures_total{step}: a step that gave up. OPS-04 alerts on
    any increase."""

    def declare_steps(self, *steps: str) -> None:
        """Zero every step's series at start-up, so the first failure is an increase."""
        declare(self.failures, *({"step": s} for s in steps))
        declare(
            self.runs,
            *({"step": s, "outcome": o} for s in steps for o in ("succeeded", "retried", "failed")),
        )


@cache
def provisioning_metrics() -> ProvisioningMetrics:
    return ProvisioningMetrics(
        runs=counter(
            "pathcreators_provisioning_runs_total",
            "Provisioning step runs by outcome.",
            ("step", "outcome"),
        ),
        failures=counter(
            "pathcreators_provisioning_failures_total",
            "Provisioning steps that failed after all retries.",
            ("step",),
        ),
    )
