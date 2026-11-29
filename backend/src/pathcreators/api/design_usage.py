"""/api/design-usage: how many design searches (Mobbin, through the design gateway) a team has
used (DES-04, OPS-01).

* ``GET /teams/{team_id}``: for the team page. The team's members, event managers of its
  event and admins; anyone else gets the same 404 as for a team that doesn't exist.
* ``GET /events/{event_id}/teams``: every team of an event, most used first (event managers
  and admins: the console).

The numbers are the design gateway's batched counts (``gateway/metering/design.py``), seconds
behind live. Answers are never cached by shared caches. Never a query or a result: those are
not stored (DES-07).

Importing this module registers the console overview's design column
(``console_overview.design.set_design_usage_provider``), so it fills in when the API starts.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import select

from pathcreators.console_overview.design import set_design_usage_provider
from pathcreators.design_gateway.usage import (
    EventDesignUsageOut,
    TeamDesignUsageOut,
    event_views,
    overview_provider,
)
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import CurrentUser, Db, require_event_role
from pathcreators.security.auth.roles import Principal

router = APIRouter(prefix="/api/design-usage", tags=["design-usage"])
set_design_usage_provider(overview_provider)

Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]
NO_STORE = {"Cache-Control": "no-store"}


def _not_found(what: str = "team") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "not_found", "message": f"We can't find that {what}."},
    )


@router.get(
    "/teams/{team_id}",
    summary="How many design searches your team has used (team page)",
    response_model=TeamDesignUsageOut,
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def read_team_design_usage(team_id: uuid.UUID, user: CurrentUser, db: Db) -> JSONResponse:
    team = await db.get(Team, team_id)
    if team is None:
        raise _not_found()
    member = await membership_of(db, team.id, user.user_id)
    if member is None and not await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        raise _not_found()
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - foreign key
        raise _not_found()
    (view,) = await event_views(db, event, [team])
    return JSONResponse(view.model_dump(mode="json"), headers=NO_STORE)


@router.get(
    "/events/{event_id}/teams",
    summary="Design searches used by every team of an event, most used first (managers)",
    response_model=EventDesignUsageOut,
)
async def read_event_design_usage(event_id: uuid.UUID, user: Manager, db: Db) -> JSONResponse:
    event = await db.get(Event, event_id)
    if event is None:
        raise _not_found("event")
    teams = list(
        (await db.execute(select(Team).where(Team.event_id == event.id).order_by(Team.name)))
        .scalars()
        .all()
    )
    views = await event_views(db, event, teams)
    views.sort(key=lambda v: (-v.percent_used, v.team_name))
    body = EventDesignUsageOut(event_id=event.id, teams=views)
    return JSONResponse(body.model_dump(mode="json"), headers=NO_STORE)
