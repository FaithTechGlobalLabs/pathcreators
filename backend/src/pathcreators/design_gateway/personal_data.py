"""Design usage counts in the personal-data extension point (E14.S5, ``pathcreators.privacy``).

``design_usage`` names a person only through ``builder_id`` (``ON DELETE SET NULL``: account
deletion keeps the team's counts without the person, so no erase step is needed).

* ``design.usage`` retention: ``metering_builder_detail_days`` (30, shared with the AI usage
  records) after an event ends, clear ``builder_id``; the per-team counts stay.
* Export: a member's own design search counts, per team, event and tool.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.gateway.metering.models import DesignUsage
from pathcreators.gateway.metering.settings import MeteringSettings
from pathcreators.privacy import personal_data_source, retention_policy
from pathcreators.settings import get_settings

POLICY_NAME = "design.usage"


def _describe() -> str:
    days = get_settings(MeteringSettings).metering_builder_detail_days
    return (
        f"Who made design searches (builder id) is cleared from design usage counts {days} "
        "days after the event ends (PATHCREATORS_METERING_BUILDER_DETAIL_DAYS); per-team counts "
        "are kept. Queries and results are never stored."
    )


@retention_policy(POLICY_NAME, description=_describe())
async def design_usage_retention(db: AsyncSession, now: datetime) -> int:
    days = get_settings(MeteringSettings).metering_builder_detail_days
    ended = select(Event.id).where(Event.ends_at < now - timedelta(days=days)).scalar_subquery()
    cleared = await db.execute(
        update(DesignUsage)
        .where(DesignUsage.event_id.in_(ended), DesignUsage.builder_id.is_not(None))
        .values(builder_id=None)
        .returning(DesignUsage.id)
    )
    return len(cleared.all())


async def export_design_usage(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(DesignUsage)
        .where(DesignUsage.builder_id == user_id)
        .order_by(DesignUsage.first_used_at)
    )
    return [
        {
            "team_id": str(r.team_id),
            "event_id": str(r.event_id),
            "tool": r.tool,
            "searches": r.requests,
            "failed": r.failed,
            "refused": r.refused,
            "results": r.results,
            "first_used_at": r.first_used_at.isoformat(),
            "last_used_at": r.last_used_at.isoformat(),
        }
        for r in rows.scalars()
    ]


personal_data_source("design_usage", export=export_design_usage)
