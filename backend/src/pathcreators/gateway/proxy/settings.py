"""Settings for the streaming proxy (the settings extension point)."""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings

EDGE_MAX_REQUEST_BYTES = 32 * 1024 * 1024
"""The edge route's limit (Helm ``routes.gatewayMaxRequestBody: 32Mi``, ADR-012)."""


class GatewayProxySettings(ModuleSettings):
    gateway_max_request_bytes: int = Field(default=EDGE_MAX_REQUEST_BYTES, ge=1024)
    """Largest request body accepted; bigger ones get 413. Matches the 32 MiB edge route so a
    request that passes Envoy also passes the gateway (and one that skips Envoy can't be
    bigger)."""
    gateway_dispatch_rounds: int = Field(default=3, ge=1, le=10)
    """How many times the proxy re-runs the pool when an upstream accepts a request and then
    dies before its first byte."""
    gateway_drain_propagation_seconds: float = Field(default=5.0, ge=0, le=60)
    """After SIGTERM, how long the pod keeps accepting connections while ``/readyz`` already
    fails, so every Envoy proxy has dropped it from its endpoints before the socket closes
    (``drain.py``)."""
    gateway_drain_seconds: float = Field(default=180.0, ge=0, le=900)
    """After SIGTERM, how long in-flight requests and streams may run before the ones still
    open end with a retryable ``overloaded_error`` event. Includes the propagation time.
    Most Claude Code answers stream for well under a minute; a long one that is cut is
    retried by Claude Code on a ready replica."""
    gateway_drain_cutoff_seconds: float = Field(default=15.0, ge=0, le=60)
    """After the bound, how long the cut streams get to send their error event, close their
    upstream connection (at most 5 s) and record their usage and settle their lease (at most
    5 s), with room for the response's own cleanup (at most 15 s when it never started)."""
    gateway_keep_alive_seconds: int = Field(default=75, ge=1, le=3600)
    """Idle keep-alive of connections from Envoy. Longer than Envoy's own idle timeout for
    the gateway route (60 s, the chart's ``routes.gatewayIdleTimeout``), so the proxy, not
    the gateway, closes idle connections: otherwise a request sent just as the gateway
    closes an idle connection fails with a 503 (a known Envoy/uvicorn race; uvicorn's
    default is 5 s)."""
    gateway_upstream_max_keepalive_connections: int = Field(default=500, ge=0)
    """Idle upstream connections one replica keeps open for reuse (at most
    ``gateway_upstream_max_connections``). Under the old fixed 100, a burst of streams ending
    together closed most of their connections, and the next requests paid a new TLS
    handshake each (E14.S2)."""
    gateway_upstream_keepalive_expiry_seconds: float = Field(default=30.0, gt=0, le=300)
    """How long an idle upstream connection is kept. A builder's next request usually
    comes within seconds (tool results), sometimes after a pause to read; kept short of the
    API's own idle timeout so the gateway never sends on a connection the API is closing."""
    gateway_backlog: int = Field(default=2048, ge=64, le=65535)
    """Listen backlog: room for a burst of new connections from the proxies."""
    gateway_public_url: str | None = None
    """The AI gateway's public address, which ``creator setup`` writes into Claude Code as
    ``ANTHROPIC_BASE_URL`` (served by ``GET /api/gateway/client-config``). Unset: derived from
    ``auth_public_base_url`` as ``https://gateway.<host>`` (the chart's gateway route, ADR-012);
    locally, with an http address, it must be set (e.g. ``http://127.0.0.1:58100``)."""
