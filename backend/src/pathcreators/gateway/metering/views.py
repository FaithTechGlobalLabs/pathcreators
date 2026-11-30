"""Usage per upstream, for the console (GW-13 "usage records show which upstream served each
request", E06.S7 T5).

* ``recent_requests``: an event's latest requests, newest first: when, team, models, the
  upstream that served it and the attempts before it, outcome, tokens and cost. No builder
  id and no content (the rows have none).
* ``usage_by_upstream``: per upstream (and served model), the requests, tokens and cost of an
  event, so an admin sees what each upstream served and cost. Read from the running totals
  the metering writer keeps (``ai_usage_upstream_totals``), never by grouping the records.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.domain.teams.models import Team
from pathcreators.gateway.metering.models import AIUsageRecord, AIUsageUpstreamTotal

MAX_RECENT = 200


class RequestOut(BaseModel):
    occurred_at: datetime
    team_id: uuid.UUID
    team_name: str
    route: str
    requested_model: str
    served_model: str
    upstream: str
    """The upstream that served it (empty when none could)."""
    attempts: list[str]
    """Upstreams tried, in order, e.g. ``["key-a:5xx", "bedrock-1:ok"]``."""
    outcome: str
    status: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: int


class UpstreamUsageOut(BaseModel):
    upstream: str
    served_model: str
    requests: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float


class EventRoutingUsageOut(BaseModel):
    event_id: uuid.UUID
    by_upstream: list[UpstreamUsageOut]
    recent: list[RequestOut]


def _usd(micros: int | None) -> float:
    return round(int(micros or 0) / MICROS_PER_USD, 6)


async def recent_requests(
    db: AsyncSession, event_id: uuid.UUID, *, limit: int = 50
) -> list[RequestOut]:
    rows = await db.execute(
        select(AIUsageRecord, Team.name)
        .join(Team, Team.id == AIUsageRecord.team_id)
        .where(AIUsageRecord.event_id == event_id)
        .order_by(AIUsageRecord.occurred_at.desc(), AIUsageRecord.id.desc())
        .limit(max(1, min(limit, MAX_RECENT)))
    )
    return [
        RequestOut(
            occurred_at=r.occurred_at,
            team_id=r.team_id,
            team_name=team_name,
            route=r.route,
            requested_model=r.requested_model,
            served_model=r.served_model,
            upstream=r.upstream,
            attempts=list(r.attempts or []),
            outcome=r.outcome,
            status=r.status,
            input_tokens=r.input_tokens + r.cache_creation_input_tokens + r.cache_read_input_tokens,
            output_tokens=r.output_tokens,
            cost_usd=_usd(r.cost_micros),
            duration_ms=r.duration_ms,
        )
        for r, team_name in rows.all()
    ]


async def usage_by_upstream(db: AsyncSession, event_id: uuid.UUID) -> list[UpstreamUsageOut]:
    """Read from ``ai_usage_upstream_totals`` (one row per team, upstream and model), not
    from the usage records: the panel polls this, and grouping a whole event's records on
    each poll read gigabytes by day 2 (E14.S6 R-43)."""
    total = AIUsageUpstreamTotal
    cost = func.sum(total.cost_micros)
    rows = await db.execute(
        select(
            total.upstream,
            total.served_model,
            func.sum(total.requests).label("requests"),
            func.sum(total.input_tokens).label("input_tokens"),
            func.sum(total.output_tokens).label("output_tokens"),
            func.sum(total.cache_read_input_tokens).label("cache_read"),
            func.sum(total.cache_creation_input_tokens).label("cache_write"),
            cost.label("cost"),
        )
        .where(total.event_id == event_id, total.upstream != "")
        .group_by(total.upstream, total.served_model)
        .order_by(cost.desc(), total.upstream)
    )
    return [
        UpstreamUsageOut(
            upstream=r.upstream,
            served_model=r.served_model,
            requests=int(r.requests),
            input_tokens=int(r.input_tokens or 0),
            output_tokens=int(r.output_tokens or 0),
            cache_read_tokens=int(r.cache_read or 0),
            cache_write_tokens=int(r.cache_write or 0),
            cost_usd=_usd(r.cost),
        )
        for r in rows
    ]


async def event_routing_usage(
    db: AsyncSession, event_id: uuid.UUID, *, limit: int = 50
) -> EventRoutingUsageOut:
    return EventRoutingUsageOut(
        event_id=event_id,
        by_upstream=await usage_by_upstream(db, event_id),
        recent=await recent_requests(db, event_id, limit=limit),
    )
