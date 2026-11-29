"""Settings for the cost model (env ``PATHCREATORS_SPEND_*``). Prices are data
(``spend_prices``); these are the rules around them. How long apps and databases are kept
after the event comes from the close policy (``ClosePolicySettings``, D-10), so the two can't
drift."""

from __future__ import annotations

from pydantic import Field

from pathcreators.settings import ModuleSettings


class SpendSettings(ModuleSettings):
    spend_provisioning_lead_hours: int = Field(default=72, ge=0, le=24 * 60)
    """How long before AI access opens a team's namespace and database are counted from, at
    event setup. A team approved earlier than that is counted from its approval."""
    spend_ci_setup_minutes: int = Field(default=30, ge=0, le=10_000)
    """Build minutes per team on top of the days of AI access: setting up the repository and
    the first deploys."""
    spend_min_ai_budget_usd: int = Field(default=1, ge=0, le=10_000)
    """Event setup refuses a spend cap that leaves a team less AI budget than this."""
