"""What the team page, ``creator status`` and the console show about AI usage (GW-09, D-06).

D-06: the quota is shown as **"% of your AI budget used"**. A team can also run out of tokens
or requests (the event's ``default_quotas``) before money, or hit the event's spend cap, so
``percent_used`` is the share of **whichever limit is closest**, and ``limiting`` names it;
the plain-words ``message`` says the same. ``percent_used`` never shows more than 100 (a
request in flight can overshoot by a little, see ``store.py``); ``used_usd`` is exact.

Numbers come from ``team_quotas``, which the gateway's metering writer updates every few
seconds (GW-05: within 5 minutes).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.domain.teams.models import Team
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.spend.costs import max_ai_budgets_micros

NEAR_LIMIT_PERCENT = 80

Status = Literal["ok", "near_limit", "reached", "not_set_up"]
Limiting = Literal["budget", "spend_cap", "tokens", "requests"]


class TeamAIUsageOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    event_id: uuid.UUID
    status: Status = Field(
        description="ok; near_limit (80 % or more); reached (AI paused); not_set_up (no quota "
        "yet: the team isn't approved, or its quota is being created)"
    )
    percent_used: int = Field(ge=0, le=100, description="Share of the closest limit used")
    limiting: Limiting | None = Field(description="Which limit percent_used is about")
    budget_percent_used: int = Field(ge=0, le=100, description="Share of the AI budget used")
    used_usd: float = Field(description="AI spend so far, US dollars")
    budget_usd: float = Field(
        description="The team's AI budget: the lower of its own and what the spend cap allows "
        "after its fixed costs (what the gateway enforces)"
    )
    spend_cap_usd: int = Field(description="The event's spend cap per team")
    tokens_used: int
    tokens_limit: int
    requests_used: int
    requests_limit: int
    rate_per_minute: int = Field(description="Requests per minute for the whole team")
    max_concurrent: int
    last_used_at: datetime | None
    message: str = Field(description="One plain sentence for the team page and the CLI")


class EventAIUsageOut(BaseModel):
    event_id: uuid.UUID
    teams: list[TeamAIUsageOut]


def _percent(used: int, limit: int) -> float:
    if limit <= 0:
        return 100.0
    return used * 100 / limit


def usage_view(
    team: Team, event: Event, quota: TeamQuota | None, *, ai_cap_micros: int | None = None
) -> TeamAIUsageOut:
    """``ai_cap_micros``: the most AI the cap allows this team, as the gateway enforces it (the
    cap minus its fixed costs, ``spend.costs.max_ai_budget_micros``, E13.S3). Without it, the
    whole cap (only for callers that can't read it)."""
    cap_micros = event.spend_cap_usd * MICROS_PER_USD if ai_cap_micros is None else ai_cap_micros
    if quota is None:
        return TeamAIUsageOut(
            team_id=team.id,
            team_name=team.name,
            event_id=event.id,
            status="not_set_up",
            percent_used=0,
            limiting=None,
            budget_percent_used=0,
            used_usd=0.0,
            budget_usd=0.0,
            spend_cap_usd=event.spend_cap_usd,
            tokens_used=0,
            tokens_limit=0,
            requests_used=0,
            requests_limit=0,
            rate_per_minute=0,
            max_concurrent=0,
            last_used_at=None,
            message="Your team's AI budget is set up when the team is approved.",
        )
    budget = min(quota.budget_micros, cap_micros)
    shares: list[tuple[float, Limiting]] = [
        (
            _percent(quota.used_micros, budget),
            "spend_cap" if cap_micros < quota.budget_micros else "budget",
        ),
        (_percent(quota.used_tokens, quota.token_limit), "tokens"),
        (_percent(quota.used_requests, quota.request_limit), "requests"),
    ]
    top, limiting = max(shares, key=lambda s: s[0])
    budget_share = shares[0][0]
    percent = min(100, int(top))
    status: Status = (
        "reached" if top >= 100 else "near_limit" if top >= NEAR_LIMIT_PERCENT else "ok"
    )
    if status == "reached":
        message = {
            "budget": "Your team has used all of its AI budget, so AI is paused. Ask an "
            "organiser at the help desk if you need more.",
            "spend_cap": "Your team has reached the event's spend cap, so AI is paused. Ask an "
            "organiser at the help desk if you need more.",
            "tokens": "Your team has used all of its AI tokens, so AI is paused. Ask an "
            "organiser at the help desk if you need more.",
            "requests": "Your team has used all of its AI requests, so AI is paused. Ask an "
            "organiser at the help desk if you need more.",
        }[limiting]
    elif limiting in ("budget", "spend_cap"):
        message = f"Your team has used {percent}% of its AI budget."
    else:
        message = (
            f"Your team has used {percent}% of its AI {limiting} "
            f"({min(100, int(budget_share))}% of its AI budget)."
        )
    if status == "near_limit":
        message += " Use it wisely: when it runs out, AI pauses for the whole team."
    return TeamAIUsageOut(
        team_id=team.id,
        team_name=team.name,
        event_id=event.id,
        status=status,
        percent_used=percent,
        limiting=limiting,
        budget_percent_used=min(100, int(budget_share)),
        used_usd=round(quota.used_micros / MICROS_PER_USD, 4),
        budget_usd=round(budget / MICROS_PER_USD, 4),
        spend_cap_usd=event.spend_cap_usd,
        tokens_used=quota.used_tokens,
        tokens_limit=quota.token_limit,
        requests_used=quota.used_requests,
        requests_limit=quota.request_limit,
        rate_per_minute=quota.rate_per_minute,
        max_concurrent=quota.max_concurrent,
        last_used_at=quota.last_used_at,
        message=message,
    )


async def team_usage(db: AsyncSession, team: Team) -> TeamAIUsageOut:
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - foreign key
        raise LookupError("event")
    quota = (
        await db.execute(
            select(TeamQuota).where(TeamQuota.team_id == team.id, TeamQuota.service == AI)
        )
    ).scalar_one_or_none()
    caps = await max_ai_budgets_micros(db, event, [team.id])
    return usage_view(team, event, quota, ai_cap_micros=caps[team.id])


async def event_usage(db: AsyncSession, event: Event) -> EventAIUsageOut:
    rows = (
        await db.execute(
            select(Team, TeamQuota)
            .outerjoin(TeamQuota, (TeamQuota.team_id == Team.id) & (TeamQuota.service == AI))
            .where(Team.event_id == event.id)
            .order_by(Team.name)
        )
    ).all()
    caps = await max_ai_budgets_micros(db, event, [team.id for team, _ in rows])
    views = [
        usage_view(team, event, quota, ai_cap_micros=caps.get(team.id)) for team, quota in rows
    ]
    views.sort(key=lambda v: (-v.percent_used, v.team_name))
    return EventAIUsageOut(event_id=event.id, teams=views)
