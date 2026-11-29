"""Settings for team quotas and rate limits (the settings extension point, GW-06, D-06).

Each is read from ``PATHCREATORS_<FIELD>``. The quota numbers are only the **defaults a new
team quota starts from**; a team's own row (``team_quotas``) is what the gateway enforces.
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class QuotaSettings(ModuleSettings):
    quota_ai_budget_share_of_cap: float = Field(default=0.8, gt=0, le=1)
    """The AI budget a team starts with, as a share of the event's per-team spend cap (D-06:
    the quota is cost, the cap is money). The rest of the cap is left for hosting, the team
    database and CI (COST-01); E13.S3 replaces this with "cap minus fixed costs"."""
    quota_rate_per_minute: int = Field(default=120, ge=1)
    """Requests per minute a team's token bucket refills by (all its builders together)."""
    quota_burst: int = Field(default=60, ge=1)
    """Requests a team can send at once before the rate applies (the bucket's size)."""
    quota_max_concurrent: int = Field(default=12, ge=1)
    """Requests a team may have in flight at once (two per builder of a six-person team).
    Also a factor of the overshoot bound (see ``store.py``)."""
    quota_lease_seconds: int = Field(default=120, ge=10)
    """How long an admitted request holds its place and reservation without a heartbeat.
    Streams renew it every ``quota_lease_renew_seconds``, so a crashed replica frees its
    team's places within this time."""
    quota_lease_renew_seconds: int = Field(default=30, ge=1)
    """How often an in-flight stream renews its lease."""
    quota_estimate_output_tokens: int = Field(default=4096, ge=1)
    """Output tokens the per-model reservation assumes (capped by the request's
    ``max_tokens``); together with ``quota_estimate_fresh_input_tokens`` (and the rest of the
    request at the cache-read price) it is a p90-style cost of one Claude Code request."""
    quota_estimate_fresh_input_tokens: int = Field(default=2000, ge=0)
    quota_estimate_request_bytes: int = Field(default=200_000, ge=0)
    """Request size the admission reservation assumes when the request doesn't say
    (no ``content-length``)."""
    quota_min_reservation_micros: int = Field(default=1_000, ge=0)
    """Cost held for a request while it runs (at least this; else the team's average)."""
    quota_max_reservation_micros: int = Field(default=500_000, ge=0)
    quota_cache_seconds: float = Field(default=10.0, ge=0)
    """How long the gateway keeps a team's limits in memory (changes apply within it)."""
    quota_rate_limit_client_retry: bool = True
    """Let Claude Code retry a rate-limited request by itself (``x-should-retry: true`` with
    ``retry-after``), so a short burst is smoothed instead of failing the turn. Off: the
    builder sees "try again in N seconds" at once. Quota, cap, suspension and window denials
    are never retried."""
    quota_sweep_seconds: int = Field(default=300, ge=60)
    """How often the worker makes sure every approved team has its AI quota (a safety net
    for the outbox subscriber). Must divide an hour."""
