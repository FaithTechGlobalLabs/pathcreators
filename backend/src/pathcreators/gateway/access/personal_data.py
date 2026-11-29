"""AI access suspensions in the personal-data extension point (GW-08, E06.S4, NFR-11).

A builder's suspension can carry a free-text reason a manager wrote about them. It lives only
on the ``access_suspensions`` row (the audit log records that a reason was given, not its
text), is visible to the event's managers only, and goes:

* **when the suspension is lifted**: restoring deletes the row;
* **when the account is deleted**: ``erase`` deletes the person's rows (the ``users`` foreign
  key would cascade too; this keeps it explicit and inside the deletion's transaction);
* **30 days after the event ends**: the ``access.suspensions`` retention policy deletes every
  suspension of an event that ended more than 30 days ago (access ended with the event, so
  nothing is lost but the reason).

The member's export shows their own suspensions, reason included: it is data about them.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.gateway.access.models import AccessSuspension
from pathcreators.privacy import personal_data_source, retention_policy

POLICY = "access.suspensions"
KEEP_AFTER_EVENT = timedelta(days=30)


@retention_policy(
    POLICY,
    description="AI access suspensions (and their reasons), 30 days after the event ends.",
)
async def delete_old_suspensions(db: AsyncSession, now: datetime) -> int:
    ended = select(Event.id).where(Event.ends_at < now - KEEP_AFTER_EVENT).scalar_subquery()
    result = await db.execute(
        delete(AccessSuspension)
        .where(AccessSuspension.event_id.in_(ended))
        .returning(AccessSuspension.id)
    )
    return len(result.all())


async def export_suspensions(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(AccessSuspension, Event.name)
        .join(Event, Event.id == AccessSuspension.event_id)
        .where(AccessSuspension.user_id == user_id)
        .order_by(AccessSuspension.suspended_at)
    )
    return [
        {
            "event": name,
            "event_id": str(s.event_id),
            "team_id": str(s.team_id),
            "suspended_at": s.suspended_at.isoformat(),
            "reason": s.reason,
        }
        for s, name in rows
    ]


async def erase_suspensions(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        delete(AccessSuspension)
        .where(AccessSuspension.user_id == user_id)
        .returning(AccessSuspension.id)
    )
    return len(result.all())


personal_data_source("ai_access_suspensions", export=export_suspensions, erase=erase_suspensions)
