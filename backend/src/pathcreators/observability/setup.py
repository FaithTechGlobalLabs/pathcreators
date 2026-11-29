"""One call that wires metrics and error reporting into a FastAPI app.

    install_observability(app, settings, component="api")

The api app factory calls it; the gateway (E06) and any other ASGI process call it the
same way with their own ``component`` name. Workers without an HTTP app call
``init_sentry`` and ``start_metrics_server`` directly.
"""

from __future__ import annotations

import asyncio

import structlog
from fastapi import FastAPI

from pathcreators.observability.errors import init_sentry
from pathcreators.observability.metrics import MetricsMiddleware, start_metrics_server
from pathcreators.observability.settings import ObservabilitySettings
from pathcreators.settings import Environment, Settings, get_settings

log = structlog.get_logger(__name__)


class ObservabilityConfigError(RuntimeError):
    """Unsafe observability settings. The process refuses to start."""


def install_observability(
    app: FastAPI,
    settings: Settings,
    *,
    component: str,
    observability: ObservabilitySettings | None = None,
) -> None:
    obs = observability or get_settings(ObservabilitySettings)
    if obs.observability_debug_endpoints and settings.environment is Environment.PRODUCTION:
        raise ObservabilityConfigError(
            "observability_debug_endpoints must stay off in production "
            "(remove PATHCREATORS_OBSERVABILITY_DEBUG_ENDPOINTS)"
        )
    app.state.observability = obs
    # Caps concurrent forwards through the browser tunnel (api/observability.py).
    app.state.sentry_tunnel_slots = asyncio.Semaphore(obs.sentry_tunnel_concurrency)
    app.state.sentry_enabled = init_sentry(
        obs, environment=settings.environment.value, component=component
    )
    app.add_middleware(MetricsMiddleware, component=component)
    if obs.metrics_port is not None and start_metrics_server(obs.metrics_port):
        log.info("metrics.serving", port=obs.metrics_port, path="/metrics")
