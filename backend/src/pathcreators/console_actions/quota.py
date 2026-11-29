"""See and change a team's AI quota from the console (OPS-02 "adjust quotas", GW-02, D-06).

The change itself is the gateway's (``gateway/quota/service.py: set_team_quota``), the same one
``python -m pathcreators.gateway.quota set`` makes; here it is made by a signed-in manager:
the team's ``team_quotas`` row (``service='ai'``) gets the new limits, ``source`` becomes
``manual`` (so later changes to the event's defaults leave it alone, ``provision.py``) and
``quota.changed`` is audited with the values before and after, as that manager. Every gateway
replica reads the row within ``quota_cache_seconds``; usage so far is kept, so lowering a limit
below it pauses the team's AI at once. The event's spend cap still applies on top of the
budget (the gateway uses the lower of the two).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.console_actions.errors import ConsoleActionError
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.domain.teams.models import Team
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.gateway.quota.service import (
    QUOTA_REASON_MAX_LENGTH,
    QuotaChange,
    QuotaChangeError,
    set_team_quota,
)
from pathcreators.spend.costs import max_ai_budget_micros

REASON_MAX_LENGTH = QUOTA_REASON_MAX_LENGTH


class TeamQuotaIn(BaseModel):
    """New values for the fields to change; leave the others out. The reason is optional and
    kept in the audit log."""

    model_config = ConfigDict(extra="forbid")

    budget_usd: Decimal | None = Field(default=None, description="The AI budget, US dollars")
    token_limit: int | None = None
    request_limit: int | None = None
    rate_per_minute: int | None = None
    burst: int | None = None
    max_concurrent: int | None = None
    reason: str | None = Field(default=None, max_length=REASON_MAX_LENGTH * 2)


class TeamQuotaOut(BaseModel):
    """The team's AI quota as stored (not capped), with what it has used so far."""

    team_id: str
    team_name: str
    event_id: str
    set_up: bool = Field(description="False until the team is approved and its quota exists")
    source: Literal["event_defaults", "manual"] | None = Field(
        description="event_defaults: follows the event; manual: someone changed it"
    )
    budget_usd: float
    spend_cap_usd: int = Field(description="The event's spend cap per team, applied on top")
    max_budget_usd: float = Field(
        description="The most AI budget the team may have: the spend cap minus its fixed costs "
        "(hosting, database, builds; E13.S3). Higher budgets are refused"
    )
    token_limit: int
    request_limit: int
    rate_per_minute: int
    burst: int
    max_concurrent: int
    used_usd: float
    used_tokens: int
    used_requests: int


class TeamQuotaChangeOut(BaseModel):
    changed: bool = Field(description="False if every value already was that (nothing written)")
    quota: TeamQuotaOut
    warnings: list[str] = Field(
        description="Limits now at or below what the team has used (its AI pauses), in words"
    )


def _usd(micros: int) -> float:
    return micros / MICROS_PER_USD


def quota_out(
    team: Team, event: Event, quota: TeamQuota | None, *, max_micros: int
) -> TeamQuotaOut:
    if quota is None:
        return TeamQuotaOut(
            team_id=str(team.id), team_name=team.name, event_id=str(team.event_id),
            set_up=False, source=None, budget_usd=0, spend_cap_usd=event.spend_cap_usd,
            max_budget_usd=_usd(max_micros),
            token_limit=0, request_limit=0, rate_per_minute=0, burst=0, max_concurrent=0,
            used_usd=0, used_tokens=0, used_requests=0,
        )  # fmt: skip
    return TeamQuotaOut(
        team_id=str(team.id),
        team_name=team.name,
        event_id=str(team.event_id),
        set_up=True,
        source="manual" if quota.source == "manual" else "event_defaults",
        budget_usd=_usd(quota.budget_micros),
        spend_cap_usd=event.spend_cap_usd,
        max_budget_usd=_usd(max_micros),
        token_limit=quota.token_limit,
        request_limit=quota.request_limit,
        rate_per_minute=quota.rate_per_minute,
        burst=quota.burst,
        max_concurrent=quota.max_concurrent,
        used_usd=_usd(quota.used_micros),
        used_tokens=quota.used_tokens,
        used_requests=quota.used_requests,
    )


async def _quota(db: AsyncSession, team: Team, *, for_update: bool = False) -> TeamQuota | None:
    query = select(TeamQuota).where(TeamQuota.team_id == team.id, TeamQuota.service == AI)
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def _out(db: AsyncSession, team: Team, quota: TeamQuota | None) -> TeamQuotaOut:
    event = await db.get(Event, team.event_id)
    assert event is not None  # noqa: S101 - foreign key
    most = await max_ai_budget_micros(db, event, team.id)
    return quota_out(team, event, quota, max_micros=most)


async def read_quota(db: AsyncSession, team: Team) -> TeamQuotaOut:
    return await _out(db, team, await _quota(db, team))


async def set_quota(
    db: AsyncSession, team: Team, body: TeamQuotaIn, *, actor: audit.Actor
) -> TeamQuotaChangeOut:
    """Apply ``body`` with the gateway's own quota change (``set_team_quota``, also behind the
    admin command), audited as ``actor``. Never commits."""
    change = QuotaChange(**body.model_dump())
    try:
        result = await set_team_quota(db, team, change, actor=actor)
    except QuotaChangeError as error:
        raise ConsoleActionError(error.code, error.message, error.status, error.fields) from None
    return TeamQuotaChangeOut(
        changed=result.changed,
        quota=await _out(db, team, result.quota),
        warnings=result.warnings,
    )
