"""Personal data in usage records: retention and export (NFR-11, D-10).

Usage rows name a person only through ``builder_id`` (a foreign key to ``users`` with
``ON DELETE SET NULL``: deleting an account keeps its usage, which still counts towards the
team's spend, without the person) and ``token_id`` (the builder token's id).

* ``usage_retention``: ``metering_builder_detail_days`` (30) after an event ends, clear the
  builder and token ids of its rows. Aggregated usage stays: team, event, model, upstream,
  tokens and cost per request, and the team totals in ``team_quotas``. With
  ``metering_usage_record_days`` set, the anonymised rows are deleted that long after the
  event ends too. Idempotent, never commits.
* ``export_usage``: a member's own usage for their data export, summed per day, team, event,
  model and upstream (counts, tokens, cost); never anyone else's.

Registered with the platform's personal-data extension point in ``personal_data.py``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.gateway.metering.models import AIUsageRecord
from pathcreators.gateway.metering.settings import MeteringSettings
from pathcreators.settings import get_settings

POLICY_NAME = "usage.records"


def _ended_before(cutoff: datetime) -> Any:
    return select(Event.id).where(Event.ends_at < cutoff).scalar_subquery()


async def usage_retention(
    db: AsyncSession, now: datetime, *, settings: MeteringSettings | None = None
) -> int:
    """Clear (and, if configured, delete) usage rows past their period. Returns the rows
    touched."""
    settings = settings or get_settings(MeteringSettings)
    touched = 0
    detail_cutoff = now - timedelta(days=settings.metering_builder_detail_days)
    cleared = await db.execute(
        update(AIUsageRecord)
        .where(
            AIUsageRecord.event_id.in_(_ended_before(detail_cutoff)),
            (AIUsageRecord.builder_id.is_not(None)) | (AIUsageRecord.token_id.is_not(None)),
        )
        .values(builder_id=None, token_id=None)
        .returning(AIUsageRecord.id)
    )
    touched += len(cleared.all())
    if settings.metering_usage_record_days is not None:
        row_cutoff = now - timedelta(days=settings.metering_usage_record_days)
        gone = await db.execute(
            delete(AIUsageRecord)
            .where(AIUsageRecord.event_id.in_(_ended_before(row_cutoff)))
            .returning(AIUsageRecord.id)
        )
        touched += len(gone.all())
    return touched


def describe(settings: MeteringSettings | None = None) -> str:
    settings = settings or get_settings(MeteringSettings)
    text = (
        f"Who made each AI request (builder and token ids) is cleared from usage records "
        f"{settings.metering_builder_detail_days} days after the event ends "
        "(PATHCREATORS_METERING_BUILDER_DETAIL_DAYS); per-team and per-event usage is kept"
    )
    if settings.metering_usage_record_days is not None:
        text += (
            f", and the rows are deleted {settings.metering_usage_record_days} days after it "
            "ends (PATHCREATORS_METERING_USAGE_RECORD_DAYS)"
        )
    return text + "."


async def export_usage(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    """The member's own AI usage, per day, team, event, model and upstream."""
    day = func.date_trunc("day", AIUsageRecord.occurred_at)
    rows = await db.execute(
        select(
            day.label("day"),
            AIUsageRecord.team_id,
            AIUsageRecord.event_id,
            AIUsageRecord.served_model,
            AIUsageRecord.upstream,
            func.count().label("requests"),
            func.sum(AIUsageRecord.input_tokens).label("input_tokens"),
            func.sum(AIUsageRecord.output_tokens).label("output_tokens"),
            func.sum(AIUsageRecord.cache_creation_input_tokens).label("cache_write_tokens"),
            func.sum(AIUsageRecord.cache_read_input_tokens).label("cache_read_tokens"),
            func.sum(AIUsageRecord.cost_micros).label("cost_micros"),
        )
        .where(AIUsageRecord.builder_id == user_id)
        .group_by(
            day,
            AIUsageRecord.team_id,
            AIUsageRecord.event_id,
            AIUsageRecord.served_model,
            AIUsageRecord.upstream,
        )
        .order_by(day)
    )
    return [
        {
            "day": r.day.date().isoformat(),
            "team_id": str(r.team_id),
            "event_id": str(r.event_id),
            "model": r.served_model,
            "upstream": r.upstream,
            "requests": int(r.requests),
            "input_tokens": int(r.input_tokens or 0),
            "output_tokens": int(r.output_tokens or 0),
            "cache_write_tokens": int(r.cache_write_tokens or 0),
            "cache_read_tokens": int(r.cache_read_tokens or 0),
            "cost_usd": round(int(r.cost_micros or 0) / MICROS_PER_USD, 6),
        }
        for r in rows
    ]
