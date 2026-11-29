"""/api/inspiration: design inspiration (Mobbin) on the team page (E10.S3, DES-06, D-02).

* ``GET /teams/{team_id}``: whether the team can search now and how many design searches it
  has left. Spends nothing.
* ``POST /teams/{team_id}/search``: one search, through the design gateway's service layer,
  so it counts against the team's design quota like a search from Claude Code.

Only the team's signed-in members may search; anyone else (event managers and admins
included, and other teams' members) gets the same 404 as for a team that doesn't exist. When
the licence switch is off (``PATHCREATORS_INSPIRATION_WEB_SEARCH``, off by default in staging
and production until D-02 is confirmed) the status says why and a search is refused (403
``inspiration_off``); when the search couldn't be set up (no database, no Redis where it is
required, a configuration error) it says "not set up" (503 ``upstream_not_configured``).
Answers are never cached (DES-07). The logic is in ``inspiration/``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from pathcreators.domain.teams.models import Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.inspiration.service import (
    NOT_SET_UP_MESSAGE,
    OFF_MESSAGE,
    InspirationResultsOut,
    InspirationSearchIn,
    InspirationStatusOut,
    Refused,
    unavailable_state,
    web_search_of,
    web_search_running,
)
from pathcreators.security.auth.dependencies import CurrentUser, Db

router = APIRouter(prefix="/api/inspiration", tags=["inspiration"], lifespan=web_search_running)

NO_STORE = {"Cache-Control": "no-store"}


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "not_found", "message": "We can't find that team."},
    )


async def _member_team(db: Db, team_id: uuid.UUID, user: CurrentUser) -> Team:
    team = await db.get(Team, team_id)
    if team is None or await membership_of(db, team.id, user.user_id) is None:
        raise _not_found()
    return team


def _problem(refused: Refused) -> JSONResponse:
    headers = dict(NO_STORE)
    if refused.retry_after is not None:
        headers["Retry-After"] = str(refused.retry_after)
    detail: dict[str, object] = {"code": refused.code, "message": refused.message}
    if refused.retry_after is not None:
        detail["retry_after"] = refused.retry_after
    return JSONResponse({"detail": detail}, status_code=refused.status, headers=headers)


@router.get(
    "/teams/{team_id}",
    summary="Can your team search for design inspiration on the team page, and how many "
    "searches are left (spends nothing)",
    response_model=InspirationStatusOut,
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def read_inspiration_status(
    team_id: uuid.UUID, request: Request, user: CurrentUser, db: Db
) -> JSONResponse:
    await _member_team(db, team_id, user)
    search = web_search_of(request.app)
    if search is None:
        off = unavailable_state(request.app) == "off"
        out = InspirationStatusOut(
            team_id=team_id,
            state="off" if off else "not_set_up",
            message=OFF_MESSAGE if off else NOT_SET_UP_MESSAGE,
        )
    else:
        out = await search.status(user.session_id, user.user_id, team_id)
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)


@router.post(
    "/teams/{team_id}/search",
    summary="Search Mobbin for design inspiration (uses one of your team's design searches)",
    response_model=InspirationResultsOut,
    responses={
        403: {"description": "Switched off (D-02), or not allowed now (window, approval)"},
        404: {"description": "No such team, or you're not on it"},
        429: {"description": "Design quota reached, or searching too fast"},
        502: {"description": "Mobbin didn't answer properly"},
        503: {"description": "Design inspiration isn't set up, or is paused for a moment"},
    },
)
async def search_inspiration(
    team_id: uuid.UUID,
    body: InspirationSearchIn,
    request: Request,
    user: CurrentUser,
    db: Db,
) -> JSONResponse:
    await _member_team(db, team_id, user)
    await db.commit()  # don't hold a transaction open while Mobbin answers
    search = web_search_of(request.app)
    if search is None:
        if unavailable_state(request.app) == "off":
            return _problem(Refused(403, "inspiration_off", OFF_MESSAGE))
        return _problem(Refused(503, "upstream_not_configured", NOT_SET_UP_MESSAGE))
    try:
        out = await search.search(user.session_id, user.user_id, team_id, body)
    except Refused as refused:
        return _problem(refused)
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)
