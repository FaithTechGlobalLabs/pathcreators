"""Settings for upstream routing (the settings extension point)."""

from __future__ import annotations

from pydantic import Field

from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.settings import ModuleSettings


class GatewayProviderSettings(ModuleSettings):
    gateway_allowed_models: str = "claude-*"
    """Comma-separated model patterns builders may request (GW-11)."""
    gateway_default_model: str | None = None
    """Serve this instead of a disallowed model. Unset: disallowed models are refused."""
    gateway_upstream_cooldown_seconds: float = Field(default=30.0, gt=0)
    """Base circuit-breaker cooldown after an upstream fails (doubles per failure, max 8x)."""
    gateway_upstream_refresh_seconds: float = Field(default=30.0, gt=0)
    """How often the gateway re-reads the upstream list, so changes apply without a deploy."""
    gateway_credential_cache_seconds: float = Field(default=60.0, ge=0)
    """How long an opened upstream credential is kept in memory (rotation applies after it)."""
    gateway_upstream_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    gateway_upstream_read_timeout_seconds: float = Field(default=600.0, gt=0)
    """Longest silence between two chunks of an upstream response (pings come every few s)."""
    gateway_upstream_write_timeout_seconds: float = Field(default=30.0, gt=0)
    gateway_upstream_max_connections: int = Field(default=1000, ge=10)
    """Upstream connections one gateway replica may hold. A streaming answer holds one for its
    whole length (minutes), so this is sized for every builder of a large event streaming at
    once on one replica (50 teams x 6 builders, plus Claude Code's side requests), with room."""
    gateway_upstream_pool_timeout_seconds: float = Field(default=5.0, gt=0)
    """How long a request waits for a free upstream connection before the gateway answers
    "capacity busy" (a local limit: no upstream is marked failed)."""
    gateway_max_upstream_attempts: int = Field(default=3, ge=1, le=10)
    """Upstreams one request may try (each at most once), so N failing upstreams never turn
    one request into N calls, let alone N x retries."""
    gateway_upstream_trust_env: bool = False
    """Honour HTTP(S)_PROXY / netrc for upstream calls. Off: no surprise routes for keys."""

    def policy(self) -> RoutingPolicy:
        allowed = tuple(p.strip() for p in self.gateway_allowed_models.split(",") if p.strip())
        return RoutingPolicy(
            allowed_models=allowed,
            default_model=self.gateway_default_model or None,
            cooldown_seconds=self.gateway_upstream_cooldown_seconds,
        )
