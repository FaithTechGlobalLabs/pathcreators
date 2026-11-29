"""/api/ai-usage: how much of its AI budget a team has used (GW-09, GW-05, D-06).

* ``GET /teams/{team_id}``: for the team page. The team's members, and event managers of its
  event and admins; anyone else gets the same 404 as for a team that doesn't exist.
* ``GET /events/{event_id}/teams``: every team of an event, closest to its limit first (event
  managers and admins: the console).
* ``GET /me``: for ``creator status``, with the builder token (``Authorization: Bearer``),
  the team that token belongs to.

The numbers are the gateway's batched totals (``team_quotas``), seconds behind live. Answers
are never cached by shared caches. The views live in ``gateway/quota/views.py``.

Importing this module also makes the event capacity estimate (EVT-02) use the upstream
pool's declared limits (``gateway/quota/capacity.py``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from pathcreators.domain.events.capacity import set_capacity_provider
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.roles import Role
from pathcreators.gateway.quota.capacity import PoolCapacityProvider
from pathcreators.gateway.quota.views import (
    EventAIUsageOut,
    TeamAIUsageOut,
    event_usage,
    team_usage,
)
from pathcreators.security.auth.dependencies import CurrentUser, Db, require_event_role
from pathcreators.security.auth.roles import Principal
from pathcreators.security.device.lookup import find_live_token, utcnow
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import get_settings

router = APIRouter(prefix="/api/ai-usage", tags=["ai-usage"])
set_capacity_provider(PoolCapacityProvider())

Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]
NO_STORE = {"Cache-Control": "no-store"}


def _not_found(what: str = "team") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "not_found", "message": f"We can't find that {what}."},
    )


def _answer(body: TeamAIUsageOut | EventAIUsageOut) -> JSONResponse:
    return JSONResponse(body.model_dump(mode="json"), headers=NO_STORE)


@router.get(
    "/teams/{team_id}",
    summary="How much of its AI budget your team has used (team page)",
    response_model=TeamAIUsageOut,
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def read_team_usage(team_id: uuid.UUID, user: CurrentUser, db: Db) -> JSONResponse:
    team = await db.get(Team, team_id)
    if team is None:
        raise _not_found()
    member = await membership_of(db, team.id, user.user_id)
    if member is None and not await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        raise _not_found()
    return _answer(await team_usage(db, team))


@router.get(
    "/events/{event_id}/teams",
    summary="AI budget used by every team of an event, closest to its limit first (managers)",
    response_model=EventAIUsageOut,
)
async def read_event_usage(event_id: uuid.UUID, user: Manager, db: Db) -> JSONResponse:
    event = await db.get(Event, event_id)
    if event is None:
        raise _not_found("event")
    return _answer(await event_usage(db, event))


def _bearer(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


@router.get(
    "/me",
    summary="Your team's AI budget, for `creator status` (builder token)",
    response_model=TeamAIUsageOut,
    responses={401: {"description": "No valid builder token"}},
)
async def read_my_usage(request: Request, db: Db) -> JSONResponse:
    settings = get_settings(DeviceAuthSettings)
    token, pepper = _bearer(request), settings.pepper()
    live = None
    if token is not None and pepper is not None:
        live = await find_live_token(db, pepper, token, now=utcnow(), grace=settings.grace())
    if live is None:
        return JSONResponse(
            {
                "detail": {
                    "code": "not_signed_in",
                    "message": "Your sign-in isn't valid any more. Run `creator login`.",
                }
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": 'Bearer realm="pathcreators"', **NO_STORE},
        )
    team = await db.get(Team, live.row.team_id)
    if team is None:  # pragma: no cover - foreign key
        raise _not_found()
    return _answer(await team_usage(db, team))
