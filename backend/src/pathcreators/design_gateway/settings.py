"""Design gateway settings (the settings extension point, DES-03, DES-04, NFR-13).

Each is read from ``PATHCREATORS_<FIELD>``. The licence limits are **configuration, not
convention** (NFR-13): the gateway refuses a request that would take the organisation account
past them, whatever the teams' quotas say.
"""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class DesignGatewaySettings(ModuleSettings):
    design_org_requests_per_minute: int = Field(default=50, ge=1)
    """Mobbin requests per rolling minute for the **whole workspace**, every team together.
    Mobbin's REST API allows 60 per 60 s per workspace (ADR-003) and answers 429 beyond it.
    The default stays at 50, below that hard limit: our rolling window and Mobbin's need not
    line up, replicas' clocks are Redis's but Mobbin counts on arrival, and people using the
    organisation account directly share the same 60. Never set it above 60."""
    design_team_requests_per_minute: int = Field(default=10, ge=1)
    """Design requests per rolling minute for one team (all its builders together), so one
    team can't take the whole workspace limit."""
    design_max_results: int = Field(default=8, ge=1, le=24)
    """The most results one search returns."""
    design_images_per_search: int = Field(default=4, ge=0, le=12)
    """How many result images are shown to Claude (fetched for this request only, never
    kept); the rest are links."""
    design_query_max_chars: int = Field(default=200, ge=10)
    design_metering_flush_seconds: float = Field(default=5.0, gt=0)
    """How often design usage counts are written to the database (batched, off the request
    path)."""
