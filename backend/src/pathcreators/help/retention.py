"""Retention and export of help requests (NFR-11). Registered with the privacy feature by
``personal_data.py``.

* **Retention:** requests are deleted ``help_retention_days`` (default 30, the close policy
  D-10) after their event ends. A request holds a member's own words and their computer's check
  results; once the event is closed nobody needs them.
* **Export:** a member's own requests: what they wrote, the doctor report their computer sent
  (as kept, secrets removed), where each one went and the manager's note. Not the team context:
  it is about the team, not them.
* **Deletion:** ``help_requests.raised_by_user_id`` is ``ON DELETE CASCADE``, so deleting an
  account deletes its requests; a deleted manager leaves requests unassigned (``SET NULL``).
  Nothing else to erase.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.help.models import HelpRequest
from pathcreators.help.settings import HelpSettings
from pathcreators.settings import get_settings

POLICY = "help.requests"
BATCH_SIZE = 500
DESCRIPTION = (
    "Help requests (the member's message, the doctor report and the team snapshot) are deleted "
    "30 days after the event ends by default (PATHCREATORS_HELP_RETENTION_DAYS)."
)


async def delete_expired_help_requests(db: AsyncSession, now: datetime) -> int:
    """Delete requests whose event ended more than the retention period ago. Idempotent; does
    not commit (the privacy runner does, or rolls back for a dry run)."""
    cutoff = now - timedelta(days=get_settings(HelpSettings).help_retention_days)
    ended = select(Event.id).where(Event.ends_at <= cutoff).scalar_subquery()
    # In batches, so a big event never becomes one huge statement holding every row's lock.
    total = 0
    while True:
        batch = (
            select(HelpRequest.id)
            .where(HelpRequest.event_id.in_(ended))
            .limit(BATCH_SIZE)
            .scalar_subquery()
        )
        result = await db.execute(
            delete(HelpRequest).where(HelpRequest.id.in_(batch)).returning(HelpRequest.id)
        )
        deleted = len(result.all())
        total += deleted
        if deleted < BATCH_SIZE:
            return total


async def export_help_requests(db: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(HelpRequest)
        .where(HelpRequest.raised_by_user_id == user_id)
        .order_by(HelpRequest.created_at)
    )
    return [
        {
            "id": str(r.id),
            "team_id": str(r.team_id),
            "event_id": str(r.event_id),
            "sent_from": r.source,
            "message": r.message,
            "status": r.status,
            "manager_note": r.note,
            "doctor_report": r.doctor_report,
            "created_at": r.created_at.isoformat(),
            "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
        }
        for r in rows
    ]
