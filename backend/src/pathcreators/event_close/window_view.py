"""The event's AI access times, as the team page shows them to the team (E13.S1, CLS-04).

The close reminders say "your team page shows the new time if the organisers change it": this
is what makes that true. Members of the team only (anyone else: 404, as if the team didn't
exist). Read-only and cheap; the times come straight from the event, so close early and extend
(EVT-03) show at once.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.teams.service import membership_of

WindowState = Literal["upcoming", "open", "closed"]


class TeamWindowOut(BaseModel):
    team_id: uuid.UUID
    event_name: str
    timezone: str
    """The event's IANA zone: show the times in it, as the event does."""
    opens_at: datetime
    closes_at: datetime
    closed_early: bool
    """An event manager closed AI access early (EVT-03)."""
    state: WindowState


class NotFoundError(LookupError):
    pass


def state_of(opens_at: datetime, closes_at: datetime, now: datetime) -> WindowState:
    if now < opens_at:
        return "upcoming"
    return "open" if now < closes_at else "closed"


async def team_window(
    db: AsyncSession, team_id: uuid.UUID, user_id: uuid.UUID, *, now: datetime
) -> TeamWindowOut:
    team = await db.get(Team, team_id)
    if team is None or await membership_of(db, team_id, user_id) is None:
        raise NotFoundError(team_id)
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - a foreign key
        raise NotFoundError(team_id)
    return TeamWindowOut(
        team_id=team.id,
        event_name=event.name,
        timezone=event.timezone,
        opens_at=event.window_opens_at,
        closes_at=event.window_closes_at,
        closed_early=event.window_closed_early_at is not None,
        state=state_of(event.window_opens_at, event.window_closes_at, now),
    )
