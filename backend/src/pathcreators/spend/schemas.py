"""Response and request bodies for spend: prices, an event's fixed costs, the console's
estimates (COST-01, COST-03)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.spend.model import (
    FixedCosts,
    Lifetime,
    ai_budget_micros,
    minimum_cap_usd,
    shortfall_micros,
)
from pathcreators.spend.models import NOTE_MAX_LENGTH


def dollars(value: Decimal | int | float) -> float:
    return round(float(value), 4)


def micros_usd(micros: int) -> float:
    return dollars(micros / MICROS_PER_USD)


class SpendPriceOut(BaseModel):
    key: str
    label: str
    unit: str
    value: float
    default: float = Field(description="The estimated default")
    estimate: bool = Field(description="True unless someone confirmed this is a real price")
    changed: bool = Field(description="Someone set this value (it isn't the default)")
    source: str = Field(description="Where the default comes from")
    note: str | None = None


class SpendPriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Decimal = Field(ge=0, description="The new value, in the price's unit (6 decimals)")
    confirmed: bool = Field(
        default=False, description="A real price (a quote or an invoice), not an estimate"
    )
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)


class SpendTeamBudgetChangeOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    budget_from_usd: float
    budget_to_usd: float


class SpendEventImpactOut(BaseModel):
    """What a price change does to one event whose AI access hasn't opened yet."""

    id: uuid.UUID
    name: str
    over_cap: bool = Field(
        description="Its cap no longer covers a team's fixed costs and the minimum AI budget"
    )
    teams: list[SpendTeamBudgetChangeOut] = Field(
        description="Team AI budgets on the event's defaults that change"
    )


class SpendPriceChangeOut(BaseModel):
    price: SpendPriceOut
    dry_run: bool = Field(description="True: nothing was saved, this is what would happen")
    events: list[SpendEventImpactOut] = Field(
        description="Events whose AI access hasn't opened yet: their budgets follow the new "
        "price. Open and ended events keep the prices they opened with."
    )
    events_over_cap: list[SpendEventImpactOut]


class SpendFixedCostsOut(BaseModel):
    """One team's fixed costs from set-up to teardown (estimates)."""

    hosting_usd: float
    database_usd: float
    ci_usd: float
    design_usd: float
    total_usd: float

    @classmethod
    def of(cls, fixed: FixedCosts) -> SpendFixedCostsOut:
        return cls(
            hosting_usd=dollars(fixed.hosting),
            database_usd=dollars(fixed.database),
            ci_usd=dollars(fixed.ci),
            design_usd=dollars(fixed.design),
            total_usd=dollars(fixed.total),
        )


class EventSpendSummaryOut(BaseModel):
    """COST-01 on every event: what a team costs besides AI, and the AI budget that leaves."""

    window_hours: float = Field(description="How long AI access is open (builds happen then)")
    hosting_hours: float = Field(description="From set-up until the app is removed (D-10)")
    database_hours: float = Field(description="From set-up until the database is deleted (D-10)")
    fixed_per_team: SpendFixedCostsOut
    ai_budget_per_team_usd: float = Field(description="The spend cap minus the fixed costs")
    min_ai_budget_usd: int = Field(description="The least AI budget the cap must leave")
    minimum_cap_usd: int = Field(
        description="The smallest spend cap that covers the fixed costs and the minimum AI budget"
    )
    within_cap: bool
    prices_frozen: bool = Field(
        description="AI access has opened and a price changed since: the event keeps the prices "
        "it opened with"
    )
    estimate: bool = Field(description="Some prices are still estimates")

    @classmethod
    def of(
        cls,
        fixed: FixedCosts,
        lifetime: Lifetime,
        *,
        spend_cap_usd: int,
        min_ai_budget_usd: int,
        prices_frozen: bool,
        estimate: bool,
    ) -> EventSpendSummaryOut:
        return cls(
            window_hours=round(lifetime.ai_window_hours, 2),
            hosting_hours=round(lifetime.hosting_hours, 2),
            database_hours=round(lifetime.database_hours, 2),
            fixed_per_team=SpendFixedCostsOut.of(fixed),
            ai_budget_per_team_usd=micros_usd(ai_budget_micros(spend_cap_usd, fixed)),
            min_ai_budget_usd=min_ai_budget_usd,
            minimum_cap_usd=minimum_cap_usd(fixed, min_ai_budget_usd),
            within_cap=shortfall_micros(spend_cap_usd, fixed, min_ai_budget_usd) <= 0,
            prices_frozen=prices_frozen,
            estimate=estimate,
        )


class TeamSpendOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    ai_usd: float = Field(description="AI spend so far (actual, from the gateway's usage)")
    ai_budget_usd: float = Field(
        description="The AI the team can use: the lower of its own budget and the cap minus its "
        "fixed costs (what the gateway enforces)"
    )
    design_usd: float | None = Field(description="Design gateway spend; null until it exists (E10)")
    hosting_usd: float = Field(description="Estimate from set-up until the app is removed")
    database_usd: float = Field(description="Estimate from set-up until the database is deleted")
    ci_usd: float = Field(description="Estimate: builds while AI access is open, plus set-up")
    total_usd: float = Field(description="AI so far plus the estimates")
    ceiling_usd: float = Field(
        description="The most this team can cost from set-up to teardown: its AI budget plus "
        "the estimates"
    )
    database_limit_mb: int
    over_cap: bool = Field(description="Its fixed costs alone are above the spend cap")


class SpendTotalsOut(BaseModel):
    ai_usd: float
    design_usd: float | None
    hosting_usd: float
    database_usd: float
    ci_usd: float
    total_usd: float
    ceiling_usd: float


class EventSpendOut(BaseModel):
    event_id: uuid.UUID
    spend_cap_usd: int
    window_hours: float
    max_teams: int
    budget_line_usd: int = Field(
        description="The most the event can cost if every team place is taken: max teams x cap"
    )
    teams: list[TeamSpendOut] = Field(description="Approved teams, the costliest first")
    totals: SpendTotalsOut
    summary: EventSpendSummaryOut
    estimate: bool = Field(description="Some prices are still estimates")
    prices: list[SpendPriceOut] = Field(description="The prices this event is costed at")
