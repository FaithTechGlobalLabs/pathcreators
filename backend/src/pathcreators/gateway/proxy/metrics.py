"""The gateway's metrics: the objects of the platform's metric contract
(``pathcreators.observability.catalog``, ``docs/engineering/observability.md``), which the
Gateways dashboard and the OPS-04 alerts already query.

Label values stay bounded: ``route`` is one of two templates, ``model`` is the served model
(always one the policy allows or an upstream maps to), ``upstream`` an upstream name. Never
ids, tokens or content.
"""

from __future__ import annotations

from pathcreators.observability.catalog import GatewayMetrics, gateway_metrics

GATEWAY = "ai"
UPSTREAM_ERROR_REASONS = frozenset({"timeout", "connect", "5xx", "429", "invalid_response"})


def status_class(status: int) -> str:
    return f"{status // 100}xx"


def declare(routes: tuple[str, ...]) -> None:
    """Zero the request series at start-up, so the first error is an increase (OPS-04)."""
    m = gateway_metrics()
    for route in routes:
        for cls in ("2xx", "4xx", "5xx", "denied"):
            m.requests.labels(gateway=GATEWAY, route=route, status_class=cls)
    m.active_streams.labels(gateway=GATEWAY)


__all__ = [
    "GATEWAY",
    "UPSTREAM_ERROR_REASONS",
    "GatewayMetrics",
    "declare",
    "gateway_metrics",
    "status_class",
]
