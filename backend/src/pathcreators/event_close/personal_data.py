"""Close reminders in the personal-data extension point (CLS-04, NFR-11).

The reminder log (``event_close_reminders``) says which close reminders a person was sent.
It shows in their export, goes with their account (the ``users`` foreign key cascades), and
goes 30 days after the event ends (the audit log keeps that a reminder was sent).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.event_close.models import CloseReminder
from pathcreators.privacy import personal_data_source, retention_policy

POLICY = "event_close.reminders"
KEEP_AFTER_EVENT = timedelta(days=30)


@retention_policy(POLICY, description="Close reminder log, 30 days after the event ends.")
async def delete_old_reminders(db: AsyncSession, now: datetime) -> int:
    ended = select(Event.id).where(Event.ends_at < now - KEEP_AFTER_EVENT).scalar_subquery()
    result = await db.execute(
        delete(CloseReminder).where(CloseReminder.event_id.in_(ended)).returning(CloseReminder.id)
    )
    return len(result.all())


async def export_reminders(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(CloseReminder, Event.name)
        .join(Event, Event.id == CloseReminder.event_id)
        .where(CloseReminder.user_id == user_id)
        .order_by(CloseReminder.created_at)
    )
    return [
        {
            "event": name,
            "event_id": str(r.event_id),
            "hours_before": r.hours_before,
            "window_closes_at": r.window_closes_at.isoformat(),
            "sent_at": r.sent_at.isoformat() if r.sent_at else None,
        }
        for r, name in rows
    ]


personal_data_source("event_close_reminders", export=export_reminders)
