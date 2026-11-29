"""Each approved team gets a Miro board; a withdrawn or rejected team's board is archived.

``ensure_board`` and ``archive_board`` are the outbox entry points (``subscribers.py``) and the
``sync`` command's; ``replace_board`` is the leader's "new link" action. They:

* **never commit or roll back** the session they are given (the dispatcher, or the API route,
  commits their writes),
* take the team's **advisory lock** (``pg_advisory_xact_lock``, until the transaction ends), so
  the outbox, ``sync`` and a leader's request never work on one team at the same time,
* **re-read the team's current status** (a retried ``team.approved`` can arrive after a later
  ``team.rejected``): a board is made only for a team that is approved *now*, and archived only
  for one that is withdrawn or rejected *now*,
* are **idempotent**: a team has at most one ``team_boards`` row (unique ``team_id``), the Miro
  ids already stored are reused, and before making anything ``TeamBoards`` looks for what an
  earlier, rolled-back attempt made (``integrations/miro/boards.py``), so a retry never makes a
  second board.

``create_team_board`` is ADR-007's ``create_team_board(team) -> {board_id, view_link,
embed_url}``: board-per-team, or frame-per-team when the event's ``miro_mode`` says so **and**
the server allows that fallback (``PATHCREATORS_MIRO_MODE_ALLOWED=board_or_frame``).

**Withdrawn or rejected: archive, not delete (ADR-007, E08.S1 notes).** Board mode: link access
is turned off (``sharingPolicy.access = private``) and only recorded as ``archived`` once Miro
confirms it; the board stays in FaithTech's Miro team, so a re-approval (a rejected team keeps
its members) gets its work back. Frame mode: the team's frame and what is inside it are deleted
from the shared board, since everyone at the event can open that board. If either fails, the
state is ``archive_failed`` and ``sync`` tries again. Deleting boards after a retention period
belongs to the event close (E13).

**Errors.** A Miro error retrying can fix (rate limit, outage) is raised, so the outbox rolls
back and retries the event with its own backoff. (The outbox has no per-event delay hint, so a
long ``Retry-After`` from Miro isn't passed on; its backoff of 5 s doubling to an hour covers
Miro's one-minute credit window.) On the last attempt, or for an error a person has to fix (bad
token, missing template, plan limits), the failure is recorded with the reason and the event
completes; ``python -m pathcreators.domain.boards sync`` tries again later.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.boards.models import (
    ERROR_MAX_LENGTH,
    BoardMode,
    BoardState,
    EventMiroBoard,
    TeamBoard,
)
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.integrations.miro import (
    BoardLinks,
    MiroError,
    MiroNotConfiguredError,
    MiroSettings,
    TeamBoards,
    TeamRef,
    team_boards,
)
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

SYSTEM = audit.Actor.system("miro")
CLOSED = (TeamStatus.WITHDRAWN.value, TeamStatus.REJECTED.value)
DONE_ARCHIVING = (BoardState.ARCHIVED.value,)


@dataclass(frozen=True)
class Attempt:
    """Where this run stands among the outbox's attempts for the event."""

    number: int = 1
    final: bool = True
    """No retry will follow: record a failure instead of raising."""


class BoardRequestError(Exception):
    """A person's request that can't be done; ``code`` and ``message`` go to the API."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _now() -> datetime:
    return datetime.now(UTC)


def _mode_of(event: Event) -> BoardMode:
    frame = event.miro_mode == "frame_per_team" and get_settings(MiroSettings).frame_mode_allowed
    return BoardMode.FRAME if frame else BoardMode.BOARD


def _key(prefix: bytes, value: uuid.UUID) -> int:
    """Advisory-lock key, distinct from other features' locks by its two-byte prefix."""
    return int.from_bytes(prefix + value.bytes[:6], "big", signed=True)


async def _lock_team(db: AsyncSession, team_id: uuid.UUID) -> None:
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _key(b"Mt", team_id)})


def _clip(message: str) -> str:
    return message[:ERROR_MAX_LENGTH]


async def board_of(
    db: AsyncSession, team_id: uuid.UUID, *, for_update: bool = False
) -> TeamBoard | None:
    query = select(TeamBoard).where(TeamBoard.team_id == team_id)
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.scalars(query)).one_or_none()


async def _team(db: AsyncSession, team_id: uuid.UUID) -> tuple[Team, Event] | None:
    row = (
        await db.execute(
            select(Team, Event)
            .join(Event, Event.id == Team.event_id)
            .where(Team.id == team_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None


async def _record(
    db: AsyncSession,
    action: str,
    team: Team,
    details: dict[str, object],
    actor: audit.Actor = SYSTEM,
) -> None:
    await audit.record(
        db,
        actor=actor,
        action=action,
        target_type="team",
        target_id=team.id,
        event_id=team.event_id,
        team_id=team.id,
        details=details,
    )


async def create_team_board(
    db: AsyncSession, boards: TeamBoards, team: Team, event: Event, row: TeamBoard
) -> BoardLinks:
    """ADR-007's switch: the team's own board, or its frame on the event's shared board.
    Writes the Miro ids to ``row`` (and the shared board's row) as soon as they are known."""
    ref = TeamRef(team.id, team.name, event.id, event.name)
    if row.mode == BoardMode.BOARD.value:
        links = await boards.team_board(ref, board_id=row.miro_board_id)
        row.miro_board_id = links.board_id
        return links

    # Frame mode: one shared board per event, made once. Teams of one event wait for each
    # other here (until the transaction ends), so two first approvals can't make two boards.
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _key(b"Me", event.id)})
    shared_row = (
        await db.scalars(
            select(EventMiroBoard)
            .where(EventMiroBoard.event_id == event.id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    shared = await boards.shared_board(
        ref, board_id=shared_row.miro_board_id if shared_row else None
    )
    if shared_row is None:
        shared_row = EventMiroBoard(event_id=event.id, miro_board_id=shared.id, frames=0)
        db.add(shared_row)
    shared_row.miro_board_id = shared.id
    if row.miro_board_id != shared.id:
        row.miro_frame_id = None  # the shared board was replaced: the old frame is gone
    links = await boards.team_frame(shared, ref, slot=shared_row.frames, frame_id=row.miro_frame_id)
    if row.miro_frame_id != links.frame_id:
        shared_row.frames += 1
    row.miro_board_id = links.board_id
    row.miro_frame_id = links.frame_id
    return links


async def ensure_board(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    attempt: Attempt | None = None,
    boards: TeamBoards | None = None,
) -> TeamBoard | None:
    """Give an approved team its board (``team.approved``). See the module docstring."""
    attempt = attempt or Attempt()
    await _lock_team(db, team_id)
    found = await _team(db, team_id)
    if found is None:
        return None
    team, event = found
    if team.status != TeamStatus.APPROVED.value:
        log.info("boards.skip_not_approved", team_id=str(team_id), status=team.status)
        return None

    row = await board_of(db, team_id, for_update=True)
    if row is not None and row.state == BoardState.READY.value:
        return row  # already there: nothing to do
    if row is None:
        # Starts as "failed, unfinished": it is always overwritten below, or rolled back.
        row = TeamBoard(
            team_id=team.id,
            event_id=event.id,
            mode=_mode_of(event).value,
            state=BoardState.FAILED.value,
            last_error="The board wasn't finished.",
        )
        db.add(row)
    elif row.miro_board_id is None:
        row.mode = _mode_of(event).value  # nothing made yet: follow the event's current mode
    reopened = row.state in (BoardState.ARCHIVED.value, BoardState.ARCHIVE_FAILED.value)

    try:
        boards = boards or team_boards()
    except MiroNotConfiguredError as exc:
        row.state = BoardState.NOT_CONFIGURED.value
        row.last_error = _clip(exc.message)
        log.warning("boards.not_configured", team_id=str(team_id), detail=exc.message)
        await db.flush()
        return row

    try:
        links = await create_team_board(db, boards, team, event, row)
    except MiroError as exc:
        if exc.retryable and not attempt.final:
            log.warning(
                "boards.retrying", team_id=str(team_id), attempt=attempt.number, error=exc.message
            )
            raise
        row.state = BoardState.FAILED.value
        row.last_error = _clip(exc.message)
        await _record(db, "team_board.failed", team, {"mode": row.mode, "error": row.last_error})
        log.error("boards.failed", team_id=str(team_id), error=exc.message)
        await db.flush()
        return row

    row.state = BoardState.READY.value
    row.view_link = links.view_link
    row.embed_url = links.embed_url
    row.last_error = None
    row.archived_at = None
    row.ready_at = _now()
    await _record(
        db, "team_board.reopened" if reopened else "team_board.created", team, {"mode": row.mode}
    )
    log.info("boards.ready", team_id=str(team_id), mode=row.mode, reopened=reopened)
    await db.flush()
    return row


async def archive_board(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    attempt: Attempt | None = None,
    boards: TeamBoards | None = None,
) -> TeamBoard | None:
    """Close a withdrawn or rejected team's board (``team.withdrawn``, ``team.rejected``):
    link access off (board mode) or its frame deleted (frame mode). ``archived`` only once
    that is confirmed; otherwise ``archive_failed``, retried by ``sync``."""
    attempt = attempt or Attempt()
    await _lock_team(db, team_id)
    found = await _team(db, team_id)
    if found is None:
        return None
    team, _event = found
    if team.status not in CLOSED:
        log.info("boards.skip_not_closed", team_id=str(team_id), status=team.status)
        return None
    row = await board_of(db, team_id, for_update=True)
    if row is None or row.state in DONE_ARCHIVING:
        return row

    try:
        if row.miro_board_id:
            ops = boards or team_boards()
            if row.mode == BoardMode.BOARD.value:
                await ops.lock(row.miro_board_id)
            elif row.miro_frame_id:
                await ops.remove_frame(row.miro_board_id, row.miro_frame_id)
    except MiroError as exc:
        if exc.retryable and not attempt.final:
            raise
        row.state = BoardState.ARCHIVE_FAILED.value
        row.last_error = _clip(f"Couldn't close the board: {exc.message}")
        await _record(
            db, "team_board.archive_failed", team, {"mode": row.mode, "error": row.last_error}
        )
        log.error("boards.archive_failed", team_id=str(team_id), error=exc.message)
        await db.flush()
        return row

    row.state = BoardState.ARCHIVED.value
    row.archived_at = _now()
    row.last_error = None
    if row.mode == BoardMode.FRAME.value:
        row.miro_frame_id = None  # deleted
    await _record(db, "team_board.archived", team, {"mode": row.mode, "team_status": team.status})
    await db.flush()
    return row


async def replace_board(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    actor: audit.Actor,
    boards: TeamBoards | None = None,
) -> TeamBoard:
    """Give the team a new board link (a member left; the leader asked): a copy of its board,
    with the old link turned off. Board mode only. Raises ``BoardRequestError`` or
    ``MiroError``; on a Miro error nothing here has changed and running it again is safe."""
    await _lock_team(db, team_id)
    found = await _team(db, team_id)
    row = await board_of(db, team_id, for_update=True)
    if found is None or row is None:
        raise BoardRequestError("no_board", "Your team doesn't have a board yet.")
    team, event = found
    if team.status != TeamStatus.APPROVED.value or row.state != BoardState.READY.value:
        raise BoardRequestError(
            "no_board", "Your team's board isn't ready, so it can't be replaced."
        )
    if row.mode != BoardMode.BOARD.value or not row.miro_board_id:
        raise BoardRequestError(
            "shared_board",
            "Your team's frame is on a board shared by the whole event, so its link can't be "
            "changed for your team alone.",
        )
    old = row.miro_board_id
    links = await (boards or team_boards()).replace(
        TeamRef(team.id, team.name, event.id, event.name), old
    )
    row.miro_board_id = links.board_id
    row.view_link = links.view_link
    row.embed_url = links.embed_url
    row.ready_at = _now()
    await _record(db, "team_board.replaced", team, {"mode": row.mode}, actor=actor)
    log.info("boards.replaced", team_id=str(team_id))
    await db.flush()
    return row


async def teams_needing_boards(
    db: AsyncSession, *, event_id: uuid.UUID | None = None
) -> list[uuid.UUID]:
    """Approved teams whose board isn't ready (none yet, not set up, failed, archived)."""
    query = (
        select(Team.id)
        .outerjoin(TeamBoard, TeamBoard.team_id == Team.id)
        .where(Team.status == TeamStatus.APPROVED.value)
        .where((TeamBoard.id.is_(None)) | (TeamBoard.state != BoardState.READY.value))
        .order_by(Team.created_at)
    )
    if event_id is not None:
        query = query.where(Team.event_id == event_id)
    return list((await db.scalars(query)).all())


async def teams_needing_archive(
    db: AsyncSession, *, event_id: uuid.UUID | None = None
) -> list[uuid.UUID]:
    """Withdrawn or rejected teams whose board isn't confirmed closed (``archive_failed``, or a
    board left open because its event was never delivered)."""
    query = (
        select(Team.id)
        .join(TeamBoard, TeamBoard.team_id == Team.id)
        .where(Team.status.in_(CLOSED))
        .where(TeamBoard.state.not_in(DONE_ARCHIVING))
        .order_by(Team.created_at)
    )
    if event_id is not None:
        query = query.where(Team.event_id == event_id)
    return list((await db.scalars(query)).all())
