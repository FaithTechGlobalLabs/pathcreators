"""Settings for upstream routing (the settings extension point)."""

from __future__ import annotations

from urllib.parse import urlsplit

from pydantic import Field

from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.settings import ModuleSettings

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def anthropic_host_problem(base_url: str, hosts: frozenset[str], *, local: bool) -> str | None:
    """Why an ``anthropic_api`` upstream may not use ``base_url``, or ``None``."""
    parsed = urlsplit(base_url)
    host = (parsed.hostname or "").lower()
    if local and (host in LOCAL_HOSTS or host.endswith(".test")):
        return None
    if host not in hosts:
        return (
            f"an Anthropic API key upstream must point at {', '.join(sorted(hosts))} "
            "(PATHCREATORS_GATEWAY_ANTHROPIC_API_HOSTS); register any other provider as "
            "other_provider"
        )
    if parsed.scheme != "https" and host not in LOCAL_HOSTS:
        return "an Anthropic API key upstream must use https"
    return None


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
    gateway_routing_check_seconds: float = Field(default=1.0, gt=0, le=60)
    """How often a gateway replica checks the routing version in Redis. An admin's change to
    upstreams or routing policies bumps it, so the change applies within about this long."""
    gateway_health_probe_seconds: float = Field(default=30.0, ge=0)
    """Interval of the active health checks (``prober.py``). 0 turns them off."""
    gateway_anthropic_api_hosts: str = "api.anthropic.com"
    """Hosts an ``anthropic_api`` upstream may point at (comma-separated). Add a host only for
    an approved Anthropic-compatible proxy in front of Anthropic's own API (for example a
    corporate egress proxy). Anything else that speaks the Messages API is an
    ``other_provider`` and must pass the capability test. Locally and in tests, loopback and
    ``*.test`` hosts are allowed too (fakes)."""
    gateway_upstream_trust_env: bool = False
    """Honour HTTP(S)_PROXY / netrc for upstream calls. Off: no surprise routes for keys."""

    def anthropic_hosts(self) -> frozenset[str]:
        return frozenset(
            h.strip().lower() for h in self.gateway_anthropic_api_hosts.split(",") if h.strip()
        )

    def policy(self) -> RoutingPolicy:
        allowed = tuple(p.strip() for p in self.gateway_allowed_models.split(",") if p.strip())
        return RoutingPolicy(
            allowed_models=allowed,
            default_model=self.gateway_default_model or None,
            cooldown_seconds=self.gateway_upstream_cooldown_seconds,
        )
