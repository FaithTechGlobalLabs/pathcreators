"""Observability settings (the settings extension point; see pathcreators.settings)."""

from __future__ import annotations

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings


class ObservabilitySettings(ModuleSettings):
    metrics_port: int | None = Field(default=None, ge=1, le=65535)
    """Serve Prometheus metrics on this port (9100 in clusters). Off when unset (local dev,
    tests)."""

    sentry_dsn: SecretStr | None = None
    """Secret file ``sentry_dsn``. Error reporting is off when it is absent."""
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    """Share of requests traced for Sentry performance. 0 = errors only."""
    sentry_release: str | None = None
    """Release reported with every event; the chart sets the image tag (git SHA)."""

    sentry_tunnel_limit_per_ip: int = Field(default=30, ge=1)
    """Browser error envelopes one IP may send per minute through the tunnel."""
    sentry_tunnel_limit_global: int = Field(default=600, ge=1)
    """Envelopes per minute through the tunnel from everyone, so a flood cannot burn the
    Sentry quota."""
    sentry_tunnel_concurrency: int = Field(default=8, ge=1, le=64)
    """Envelopes forwarded to Sentry at the same time; more wait briefly, then get 503."""

    observability_debug_endpoints: bool = False
    """Expose ``POST /api/observability/debug/error``, which raises on purpose so you can
    check that errors reach Sentry. Local staging only; never on in production."""
