"""Run the AI gateway with graceful draining (E14.S2).

``python -m pathcreators.gateway.proxy.serve``: the chart starts the gateway with this
instead of the ``uvicorn`` command line, so SIGTERM drains (``drain.py``) instead of cutting
streams. Same options as ``docker/entrypoint.sh
gateway``: ``$PORT`` (default 8000), X-Forwarded-* trusted only from ``$FORWARDED_ALLOW_IPS``
(default 127.0.0.1), no access log (GW-10: the gateway logs one metadata line per request).

One process per pod, on purpose: the gateway's work is I/O (streams wait on the upstream),
and replicas scale it across nodes with a PodDisruptionBudget, which extra workers inside one
pod can't. E14.S2 load test: at a D-04 medium event's peak each of two processes used about
half a CPU, so one replica can carry a whole event while the other restarts.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import uvicorn

from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.settings import GatewayProviderSettings
from pathcreators.gateway.proxy.drain import (
    BACKSTOP_SECONDS,
    Drain,
    DrainingServer,
    DrainMiddleware,
    install,
)
from pathcreators.gateway.proxy.settings import GatewayProxySettings
from pathcreators.gateway.proxy.upstream_client import upstream_client
from pathcreators.settings import get_settings


def gateway_app() -> Any:
    """The gateway from its own factory, with the tuned upstream client (``upstream_client``)."""
    provider = get_settings(GatewayProviderSettings)
    proxy = get_settings(GatewayProxySettings)
    app = create_app(http_client=lambda: upstream_client(provider, proxy))
    quiet_http_client_logs(get_settings().log_level)
    return app


def quiet_http_client_logs(log_level: str) -> None:
    """httpx logs one INFO line per upstream call ("HTTP Request: POST …"), next to the
    gateway's own metadata line for the same request: double the log volume at event load
    for nothing (E14.S2). At the configured level INFO or above they are raised to WARNING (or
    the configured level, if higher); at DEBUG they are left alone, for troubleshooting."""
    configured = logging.getLevelName(log_level.upper())
    if not isinstance(configured, int) or configured <= logging.DEBUG:
        return
    for name in ("httpx2", "httpcore2", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(max(configured, logging.WARNING))


def build_server(
    *,
    host: str = "0.0.0.0",  # noqa: S104 - in a pod; the NetworkPolicy admits only Envoy
    port: int | None = None,
    app: Any | None = None,
) -> DrainingServer:
    """A draining server for ``app`` (default: ``gateway_app()``). Installs a fresh ``Drain``
    for the process before the app's lifespan starts, so the proxy service it builds uses it."""
    proxy = get_settings(GatewayProxySettings)
    drain = Drain()
    install(drain)
    gateway = app if app is not None else gateway_app()
    config = uvicorn.Config(
        DrainMiddleware(gateway, drain),
        host=host,
        port=int(os.environ.get("PORT", "8000")) if port is None else port,
        proxy_headers=True,
        forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        access_log=False,
        log_config=None,  # structlog owns logging (configure_logging in create_app)
        timeout_keep_alive=proxy.gateway_keep_alive_seconds,
        backlog=proxy.gateway_backlog,
        # Backstop only: the drain has already ended every stream by now.
        timeout_graceful_shutdown=int(BACKSTOP_SECONDS),  # DrainingServer applies it itself
        lifespan="on",
    )
    return DrainingServer(
        config,
        drain,
        propagation_seconds=proxy.gateway_drain_propagation_seconds,
        drain_seconds=proxy.gateway_drain_seconds,
        cutoff_seconds=proxy.gateway_drain_cutoff_seconds,
    )


def main() -> None:  # pragma: no cover - the container entrypoint
    build_server().run()


if __name__ == "__main__":  # pragma: no cover
    main()
