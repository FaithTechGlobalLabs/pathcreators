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

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse

from pathcreators.domain import audit
from pathcreators.domain.boards.models import BoardMode, TeamBoard
from pathcreators.domain.boards.service import BoardRequestError, board_of, replace_board
from pathcreators.domain.boards.views import TeamBoardOut, board_view
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import MemberRole, Team
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.miro import (
    MiroError,
    MiroNotConfiguredError,
    MiroNotFoundError,
    MiroSettings,
)
from pathcreators.integrations.miro.runtime import (
    check_miro_settings,
    close_team_boards,
    team_boards,
)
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
    row = await board_of(db, team.id)
    out = board_view(team, event, row, organiser=organiser, leader=leader)
    if out.status == "ready" and await _board_gone(row):
        # The embed would show Miro's own error page: say what happened instead (#17).
        out = out.model_copy(
            update={
                "status": "failed",
                "message": BOARD_GONE,
                "view_link": None,
                "embed_url": None,
                "can_replace": False,
                "problem": BOARD_GONE_PROBLEM if organiser else None,
            }
        )
    # The links are as good as edit access: keep them out of shared caches.
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)


BOARD_CHECK_SECONDS = 300.0
"""How long one answer from Miro about a board is trusted: the page polls, Miro rate-limits."""

BOARD_CHECK_FAILED_SECONDS = 30.0
"""How long a check that failed (Miro slow, down or refusing) is remembered as "unknown", so a
struggling Miro isn't asked again by every page load."""

BOARD_CHECK_TIMEOUT = 2.0
"""The whole check, retries included, never holds the team page longer than this."""

BOARD_GONE = (
    "Your team's Miro board isn't there any more: it was deleted or its link sharing was "
    "turned off in Miro. Let your event manager know, so a FaithTech admin can make a new one."
)
BOARD_GONE_PROBLEM = "Miro says the board was deleted, or its link no longer lets people edit."

_board_checks: dict[str, tuple[float, bool, float]] = {}
"""board id: (when it was asked, gone?, how long that answer holds)."""
_board_checking: dict[str, asyncio.Task[bool | None]] = {}
"""Checks in flight, one per board: concurrent page loads share it."""


def forget_board_checks() -> None:
    """Ask Miro again on the next read (tests)."""
    _board_checks.clear()


async def _ask_miro(board_id: str) -> bool | None:
    """True: gone (deleted, or no longer shared for editing). None: we couldn't tell."""
    try:
        board = await asyncio.wait_for(
            team_boards().client.get_board(board_id), timeout=BOARD_CHECK_TIMEOUT
        )
    except MiroNotFoundError:
        return True
    except (MiroError, MiroNotConfiguredError, TimeoutError):
        return None
    return board.sharing_access not in (None, "edit")


async def _board_gone(row: TeamBoard | None) -> bool:
    """Whether Miro says the team's own board is gone or no longer shared for editing. Asked at
    most every ``BOARD_CHECK_SECONDS`` per board, once at a time (single flight), for at most
    ``BOARD_CHECK_TIMEOUT``. A Miro that is slow, down or not set up counts as "not gone"
    (remembered for ``BOARD_CHECK_FAILED_SECONDS``): the page shows the board rather than
    waiting or raising a false alarm."""
    if row is None or row.mode != BoardMode.BOARD.value or not row.miro_board_id:
        return False
    board_id = row.miro_board_id
    now = time.monotonic()
    known = _board_checks.get(board_id)
    if known is not None and now - known[0] < known[2]:
        return known[1]
    task = _board_checking.get(board_id)
    if task is None:
        task = asyncio.create_task(_ask_miro(board_id))
        _board_checking[board_id] = task
        task.add_done_callback(lambda _: _board_checking.pop(board_id, None))
    answer = await asyncio.shield(task)
    if answer is None:
        _board_checks[board_id] = (time.monotonic(), False, BOARD_CHECK_FAILED_SECONDS)
        return False
    _board_checks[board_id] = (time.monotonic(), answer, BOARD_CHECK_SECONDS)
    return answer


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
