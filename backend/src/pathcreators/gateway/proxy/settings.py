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
