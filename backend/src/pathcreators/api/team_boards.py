"""/api/team-boards: a team's Miro board for its team page (E08.S1, BRN-01, BRN-02).

* ``GET /{team_id}``: the board's status and, once it is ready, its "Open in Miro" link and
  Live Embed URL.
* ``POST /{team_id}/replace``: the team leader asks for a new board link (say after someone left
  the team): the board is copied, work included, to a new board, and the old link stops working.
  The link is an edit credential that can't be taken back from one person (ADR-007), so this is
  the only way to shut out someone who has it. Board mode only.

Only the team's members, and event managers of its event and admins, get an answer; anyone
else (another team's members included) gets the same 404 as for a team that doesn't exist, so
neither board ids, links nor team ids leak (BRN-02). Boards are made by the outbox subscriber
(``domain/boards/subscribers.py``) when the team is approved, never by this read.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse

from pathcreators.domain import audit
from pathcreators.domain.boards.service import BoardRequestError, board_of, replace_board
from pathcreators.domain.boards.views import TeamBoardOut, board_view
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import MemberRole, Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.miro import MiroError, MiroSettings
from pathcreators.integrations.miro.runtime import check_miro_settings, close_team_boards
from pathcreators.security.auth.dependencies import CurrentUser, Db
from pathcreators.settings import Settings, get_settings

log = structlog.get_logger(__name__)


@asynccontextmanager
async def miro_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Refuse unsafe Miro settings at start-up (an http API URL outside local and test), say
    whether boards can be made, and close the Miro client's connections at shutdown."""
    settings = get_settings(MiroSettings)
    check_miro_settings(settings, get_settings(Settings).environment)
    missing = settings.missing()
    if missing:
        log.warning(
            "miro.not_configured",
            detail="Approved teams wait for a board until these are set",
            missing=missing,
        )
    try:
        yield
    finally:
        await close_team_boards()


router = APIRouter(prefix="/api/team-boards", tags=["team-boards"], lifespan=miro_lifespan)

NO_STORE = {"Cache-Control": "no-store"}


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "not_found", "message": "We can't find that team."},
    )


@router.get(
    "/{team_id}",
    summary="Your team's Miro board: its status, and its links once it is ready",
    response_model=TeamBoardOut,
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def read_team_board(team_id: uuid.UUID, user: CurrentUser, db: Db) -> JSONResponse:
    team = await db.get(Team, team_id)
    if team is None:
        raise _not_found()
    return await _answer(db, team, user)


async def _answer(db: Db, team: Team, user: CurrentUser) -> JSONResponse:
    membership = await membership_of(db, team.id, user.user_id)
    organiser = await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER)
    if membership is None and not organiser:
        raise _not_found()
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - foreign key
        raise _not_found()
    leader = membership is not None and membership.role == MemberRole.LEADER.value
    out = board_view(team, event, await board_of(db, team.id), organiser=organiser, leader=leader)
    # The links are as good as edit access: keep them out of shared caches.
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)


@router.post(
    "/{team_id}/replace",
    summary="Give your team a new board link and turn the old one off (team leader)",
    response_model=TeamBoardOut,
    responses={
        403: {"description": "You're on the team but not its leader"},
        404: {"description": "No such team, or you're not on it"},
        409: {"description": "The board isn't ready, or it's a frame on a shared board"},
        503: {"description": "Miro couldn't do it right now; nothing changed"},
    },
)
async def replace_team_board(team_id: uuid.UUID, user: CurrentUser, db: Db) -> JSONResponse:
    team = await db.get(Team, team_id)
    membership = await membership_of(db, team_id, user.user_id) if team else None
    if team is None or membership is None:
        raise _not_found()
    if membership.role != MemberRole.LEADER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the team leader can do this."},
        )
    try:
        await replace_board(db, team.id, actor=audit.Actor.user(user.user_id))
    except BoardRequestError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        ) from None
    except MiroError as exc:
        await db.rollback()
        log.warning("boards.replace_failed", team_id=str(team_id), error=exc.message)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "miro_unavailable",
                "message": "Miro couldn't make the new board just now. Your board and its link "
                "haven't changed. Try again in a few minutes.",
            },
        ) from None
    await db.commit()
    return await _answer(db, team, user)
