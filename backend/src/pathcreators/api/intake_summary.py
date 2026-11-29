"""/api/intake-summary: who is coming, for the event's managers (INT-04).

* ``GET /api/intake-summary/events/{event_id}``: the whole event: totals (skill mix,
  builders vs participants, device/OS mix, GitHub usernames, intake status), each team's
  summary, the members who need chasing, and when the next reminder goes out.
* ``GET /api/intake-summary/teams/{team_id}``: one team's summary.

Event managers of the event and admins only: anyone else signed in gets 403 for an event and
404 for a team (team ids reveal nothing, as in the intake API). Support needs, email addresses
and GitHub usernames are never in the answer. See ``pathcreators/domain/intake_summary``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.intake_summary.schemas import EventIntakeSummaryOut, TeamIntakeSummaryOut
from pathcreators.domain.intake_summary.service import event_summary, team_summary
from pathcreators.domain.intake_summary.settings import IntakeReminderSettings
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import CurrentUser, Db, problem, require_event_role
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings

router = APIRouter(prefix="/api/intake-summary", tags=["intake-summary"])

EventManager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]


@router.get(
    "/events/{event_id}",
    summary="Who is coming: the intake summary of every team in the event (event managers)",
    response_model=EventIntakeSummaryOut,
)
async def read_event_summary(
    event_id: uuid.UUID, user: EventManager, db: Db
) -> EventIntakeSummaryOut:
    event = await db.get(Event, event_id)
    if event is None:
        raise problem(404, "not_found", "We can't find that event.")
    return await event_summary(db, event, device_matrix(), get_settings(IntakeReminderSettings))


@router.get(
    "/teams/{team_id}",
    summary="One team's intake summary (event managers)",
    response_model=TeamIntakeSummaryOut,
)
async def read_team_summary(team_id: uuid.UUID, user: CurrentUser, db: Db) -> TeamIntakeSummaryOut:
    team = await db.get(Team, team_id)
    # Anyone but the event's managers gets 404, so team ids reveal nothing (as in the intake).
    if team is None or not await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        raise problem(404, "not_found", "We can't find that team.")
    return await team_summary(db, team, device_matrix())
