"""/api/console-overview: every team's readiness and usage, for the event's managers (E12.S1,
OPS-01).

* ``GET /api/console-overview/events/{event_id}``: one row per team taking part (pending,
  approved, rejected): members, intake, GitHub usernames, provisioning per part, repository,
  invitations, builders onboarded, AI usage and spend against the quota and cap, design usage
  (null until the design gateway exists), the last deploy, open help requests and the database
  size, with a "needs attention" flag and its reasons (``console_overview/attention.py``).

Event managers of the event and admins only: anyone else signed in gets 403, as in the intake
summary; an unknown event is 404 (for those allowed to ask). Answers are never cached by shared
caches. See ``pathcreators/console_overview``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from pathcreators.console_overview.schemas import EventOverviewOut
from pathcreators.console_overview.service import event_overview
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.teams_database import TeamsDatabaseSettings
from pathcreators.security.auth.dependencies import Db, problem, require_event_role
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings

router = APIRouter(prefix="/api/console-overview", tags=["console-overview"])

EventManager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]
NO_STORE = {"Cache-Control": "no-store"}


def utcnow() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/events/{event_id}",
    summary="Every team's readiness and usage, needing attention first (event managers)",
    response_model=EventOverviewOut,
    responses={
        403: {"description": "Not a manager of this event"},
        404: {"description": "No such event"},
    },
)
async def read_event_overview(event_id: uuid.UUID, user: EventManager, db: Db) -> JSONResponse:
    event = await db.get(Event, event_id)
    if event is None:
        raise problem(404, "not_found", "We can't find that event.")
    overview = await event_overview(
        db,
        event,
        device_matrix(),
        now=utcnow(),
        default_db_limit_mb=get_settings(TeamsDatabaseSettings).teams_database_size_limit_mb,
    )
    return JSONResponse(overview.model_dump(mode="json"), headers=NO_STORE)
