"""What the /api/events modules share: who may act on one event, the clock, the 404, and the
event as a manager sees it (``event_out``)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, status

from pathcreators.db.session import Database, get_database
from pathcreators.domain.events.counts import event_counts
from pathcreators.domain.events.models import Event
from pathcreators.domain.events.schemas import EventOut
from pathcreators.domain.events.service import capacity_of, get_event
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import Db, problem, require_event_role
from pathcreators.security.auth.roles import Principal
from pathcreators.spend.service import event_summary

Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]
"""Admins and event managers of that event (or of every event)."""
Databases = Annotated[Database, Depends(get_database)]


def _now() -> datetime:
    return datetime.now(UTC)


async def _event_or_404(db: Db, event_id: uuid.UUID, *, for_update: bool = False) -> Event:
    event = await get_event(db, event_id, for_update=for_update)
    if event is None:
        raise problem(status.HTTP_404_NOT_FOUND, "not_found", "We can't find that event.")
    return event


async def event_out(db: Db, event: Event, now: datetime) -> EventOut:
    """One event with its capacity estimate, spend summary and counts."""
    return EventOut.of(
        event,
        now=now,
        capacity=await capacity_of(db, event),
        spend=await event_summary(db, event),
        counts=(await event_counts(db, [event.id]))[event.id],
    )
