"""Help requests: make one, list them, assign and resolve them (E11.S2, TBX-04, INS-10).

Every change is audited in the same transaction (``help_request.*``); nothing here commits.
Emails go out after the commit, from the router (``notify.py``), and never undo a change.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.domain.users.models import RoleGrant, User
from pathcreators.domain.users.roles import Role
from pathcreators.help.context import team_context
from pathcreators.help.models import (
    MESSAGE_MAX_LENGTH,
    NOTE_MAX_LENGTH,
    HelpRequest,
    HelpSource,
    HelpStatus,
)
from pathcreators.help.redaction import DoctorReportError, clean_doctor_report, scrub_and_cap
from pathcreators.help.schemas import (
    DoctorSummaryOut,
    HelpCountsOut,
    HelpRequestDetailOut,
    InboxItemOut,
    MyHelpRequestOut,
    PersonOut,
    TeamHelpRequestOut,
)
from pathcreators.help.settings import HelpSettings
from pathcreators.settings import get_settings

INBOX_LIMIT = 200


class HelpError(Exception):
    """Refused, with a stable ``code`` and words for the person (NFR-08)."""

    def __init__(
        self, status: int, code: str, message: str, *, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def settings() -> HelpSettings:
    return get_settings(HelpSettings)


# --- who may do what -----------------------------------------------------------------------


def _manager_grants(event_id: uuid.UUID) -> Any:
    return or_(
        RoleGrant.role == Role.ADMIN.value,
        (RoleGrant.role == Role.EVENT_MANAGER.value)
        & (or_(RoleGrant.event_id == event_id, RoleGrant.event_id.is_(None))),
    )


async def managers_of(db: AsyncSession, event_id: uuid.UUID) -> list[User]:
    """Who a request can be assigned to: the event's managers (for this event or every
    event) and admins, whose accounts work. Sorted by name."""
    rows = await db.scalars(
        select(User)
        .join(RoleGrant, RoleGrant.user_id == User.id)
        .where(_manager_grants(event_id), User.disabled_at.is_(None))
        .distinct()
        .order_by(User.display_name, User.id)
    )
    return list(rows)


async def is_manager(db: AsyncSession, event_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return any(m.id == user_id for m in await managers_of(db, event_id))


async def managers_to_tell(db: AsyncSession, event_id: uuid.UUID) -> list[User]:
    """Who hears about a new request (TBX-04): the managers of this event; if it has none of
    its own, the managers of every event. Admins only see it on the console."""
    for scope in (RoleGrant.event_id == event_id, RoleGrant.event_id.is_(None)):
        rows = list(
            await db.scalars(
                select(User)
                .join(RoleGrant, RoleGrant.user_id == User.id)
                .where(
                    RoleGrant.role == Role.EVENT_MANAGER.value,
                    scope,
                    User.disabled_at.is_(None),
                )
                .distinct()
            )
        )
        if rows:
            return rows
    return []


# --- the rate limit ------------------------------------------------------------------------


@dataclass(frozen=True)
class RateState:
    allowed: bool
    retry_after: int | None


async def rate_state(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> RateState:
    """Per member: at most ``help_requests_per_window`` requests per window, counted from the
    database, so every API replica agrees and a restart forgets nothing."""
    config = settings()
    since = now - timedelta(seconds=config.help_rate_window_seconds)
    count, oldest = (
        await db.execute(
            select(func.count(HelpRequest.id), func.min(HelpRequest.created_at)).where(
                HelpRequest.raised_by_user_id == user_id, HelpRequest.created_at > since
            )
        )
    ).one()
    if count < config.help_requests_per_window:
        return RateState(True, None)
    wait = (oldest + timedelta(seconds=config.help_rate_window_seconds) - now).total_seconds()
    return RateState(False, max(1, int(wait) + 1))


def too_many(retry_after: int | None) -> HelpError:
    minutes = max(1, ((retry_after or 60) + 59) // 60)
    return HelpError(
        429,
        "too_many_requests",
        f"You've sent several help requests in a short time. Your event's organisers have "
        f"them all. You can send another in about {minutes} minute"
        f"{'' if minutes == 1 else 's'}; in the meantime, find an organiser in the room.",
        retry_after=retry_after,
    )


# --- making a request ----------------------------------------------------------------------


@dataclass
class Created:
    request: HelpRequest
    team: Team
    event: Event


async def create_request(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    source: HelpSource,
    message: str | None,
    raw_report: Any | None,
    now: datetime,
    literals: Sequence[str] = (),
) -> Created:
    """Make a request for a member of ``team_id``. Raises ``HelpError``: 404 not on the team,
    409 the team was withdrawn, 422 the report isn't a doctor report, 429 too many.
    ``literals`` are known secrets (the builder token that sent it) to remove wherever they
    appear."""
    # Lock the person's row: their requests are counted one at a time, across every team they
    # are on, so the rate limit holds when several arrive at once.
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())
    team = await db.get(Team, team_id)
    member = (
        await db.execute(
            select(Membership.id).where(
                Membership.team_id == team_id, Membership.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if team is None or member is None:
        raise HelpError(404, "not_found", "We can't find that team.")
    if team.status == TeamStatus.WITHDRAWN.value:
        raise HelpError(
            409, "team_withdrawn", "This team was withdrawn, so it can't ask for help here."
        )
    event = await db.get(Event, team.event_id)
    if event is None:  # pragma: no cover - foreign key
        raise HelpError(404, "not_found", "We can't find that team.")

    rate = await rate_state(db, user_id, now)
    if not rate.allowed:
        raise too_many(rate.retry_after)

    removed = 0
    text: str | None = None
    if message is not None and message.strip():
        # Scrub, then cap again: "[removed]" can be longer than what it replaced.
        scrubbed = scrub_and_cap(message.strip(), MESSAGE_MAX_LENGTH, literals=literals)
        text, removed = scrubbed.text, scrubbed.removed
    report: dict[str, Any] | None = None
    report_bytes = 0
    if raw_report is not None:
        try:
            clean = clean_doctor_report(
                raw_report, max_bytes=settings().help_doctor_report_max_bytes, literals=literals
            )
        except DoctorReportError as exc:
            raise HelpError(422, "invalid_doctor_report", exc.message) from None
        report, report_bytes = clean.report, clean.size
        removed += clean.removed

    request = HelpRequest(
        event_id=event.id,
        team_id=team.id,
        raised_by_user_id=user_id,
        source=source.value,
        message=text,
        team_context=await team_context(db, team, event, now),
        doctor_report=report,
        redactions=removed,
        status=HelpStatus.OPEN.value,
    )
    db.add(request)
    await db.flush()
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="help_request.created",
        target_type="help_request",
        target_id=request.id,
        event_id=event.id,
        team_id=team.id,
        details={
            "source": source.value,
            "has_message": text is not None,
            "has_doctor_report": report is not None,
            "doctor_report_bytes": report_bytes,
            "doctor_overall": report["overall"] if report else None,
            "redactions": removed,
        },
    )
    return Created(request, team, event)


# --- managing requests ---------------------------------------------------------------------


@dataclass
class Changes:
    """What ``update_request`` did, so the router knows whom to email."""

    assigned_to: User | None = None
    """Set when the request was just assigned to someone (not when unassigned)."""
    resolved: bool = False
    changed: list[str] = field(default_factory=list)


async def update_request(
    db: AsyncSession,
    request: HelpRequest,
    *,
    actor_id: uuid.UUID,
    fields: dict[str, Any],
    now: datetime,
) -> Changes:
    """Apply a manager's changes (``handled_by_user_id``, ``status``, ``note``; only the keys
    present). Assigning an open request moves it to in progress unless a status is given."""
    changes = Changes()
    actor = audit.Actor.user(actor_id)

    async def log(action: str, details: dict[str, Any]) -> None:
        await audit.record(
            db,
            actor=actor,
            action=action,
            target_type="help_request",
            target_id=request.id,
            event_id=request.event_id,
            team_id=request.team_id,
            details=details,
        )

    if "handled_by_user_id" in fields:
        new_handler: uuid.UUID | None = fields["handled_by_user_id"]
        if new_handler != request.handled_by_user_id:
            assignee: User | None = None
            if new_handler is not None:
                assignee = await db.get(User, new_handler)
                if assignee is None or not await is_manager(db, request.event_id, new_handler):
                    raise HelpError(
                        422,
                        "not_a_manager",
                        "You can only assign a request to one of this event's organisers.",
                    )
            previous = request.handled_by_user_id
            request.handled_by_user_id = new_handler
            request.assigned_at = now if new_handler is not None else None
            await log(
                "help_request.assigned" if new_handler else "help_request.unassigned",
                # Person keys the privacy feature pseudonymises and masks (``*_user_id``).
                {"from_user_id": previous, "to_user_id": new_handler},
            )
            changes.assigned_to = assignee
            changes.changed.append("handled_by")
            if (
                new_handler is not None
                and fields.get("status") is None
                and request.status == HelpStatus.OPEN.value
            ):
                fields = {**fields, "status": HelpStatus.IN_PROGRESS.value}

    new_status = fields.get("status")
    if new_status is not None and new_status != request.status:
        previous_status = request.status
        request.status = new_status
        request.resolved_at = now if new_status == HelpStatus.RESOLVED.value else None
        await log(
            "help_request.status_changed", {"from_status": previous_status, "to_status": new_status}
        )
        changes.resolved = new_status == HelpStatus.RESOLVED.value
        changes.changed.append("status")

    if "note" in fields and fields["note"] is not None:
        raw = fields["note"].strip()
        note = scrub_and_cap(raw, NOTE_MAX_LENGTH).text if raw else None
        if note != request.note:
            request.note = note
            # The note is for the member; the log keeps only that it changed and its length.
            await log("help_request.note_updated", {"length": len(note or "")})
            changes.changed.append("note")

    if changes.changed:
        request.updated_at = now
        await db.flush()
    return changes


# --- reading -------------------------------------------------------------------------------


async def _people(db: AsyncSession, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, User]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {u.id: u for u in await db.scalars(select(User).where(User.id.in_(wanted)))}


def person(users: dict[uuid.UUID, User], user_id: uuid.UUID | None) -> PersonOut | None:
    user = users.get(user_id) if user_id else None
    return PersonOut(user_id=user.id, display_name=user.display_name) if user else None


def doctor_summary(report: dict[str, Any] | None) -> DoctorSummaryOut | None:
    if not report:
        return None
    checks = report.get("checks") or []
    return DoctorSummaryOut(
        overall=report.get("overall", "ok"),
        failed=sum(1 for c in checks if c.get("status") == "fail"),
        warnings=sum(1 for c in checks if c.get("status") == "warn"),
        creator_version=str(report.get("creator_version") or ""),
    )


def my_view(request: HelpRequest, users: dict[uuid.UUID, User]) -> MyHelpRequestOut:
    return MyHelpRequestOut(
        id=request.id,
        status=request.status,
        source=request.source,
        message=request.message,
        created_at=request.created_at,
        updated_at=request.updated_at,
        resolved_at=request.resolved_at,
        handled_by=person(users, request.handled_by_user_id),
        note=request.note,
        has_doctor_report=request.doctor_report is not None,
        redactions=request.redactions,
    )


async def my_requests(
    db: AsyncSession, team_id: uuid.UUID, user_id: uuid.UUID
) -> list[MyHelpRequestOut]:
    rows = list(
        await db.scalars(
            select(HelpRequest)
            .where(HelpRequest.team_id == team_id, HelpRequest.raised_by_user_id == user_id)
            .order_by(HelpRequest.created_at.desc())
            .limit(50)
        )
    )
    users = await _people(db, (r.handled_by_user_id for r in rows))
    return [my_view(r, users) for r in rows]


TEAM_LIMIT = 100
UNRESOLVED = (HelpStatus.OPEN.value, HelpStatus.IN_PROGRESS.value)


async def team_counts(db: AsyncSession, team_id: uuid.UUID) -> HelpCountsOut:
    """Unresolved requests of the team by status: one statement (the team_id index)."""
    counts = dict.fromkeys(UNRESOLVED, 0)
    for value, count in await db.execute(
        select(HelpRequest.status, func.count(HelpRequest.id))
        .where(HelpRequest.team_id == team_id, HelpRequest.status.in_(UNRESOLVED))
        .group_by(HelpRequest.status)
    ):
        counts[value] = int(count)
    open_, in_progress = counts[HelpStatus.OPEN.value], counts[HelpStatus.IN_PROGRESS.value]
    return HelpCountsOut(open=open_, in_progress=in_progress, unresolved=open_ + in_progress)


async def team_requests(
    db: AsyncSession, team_id: uuid.UUID, viewer_id: uuid.UUID, *, include_resolved: bool
) -> list[TeamHelpRequestOut]:
    """The team's requests for one of its members: unresolved ones (or all), open first,
    newest first within a status. Someone else's message and note are left out."""
    query = select(HelpRequest).where(HelpRequest.team_id == team_id)
    if not include_resolved:
        query = query.where(HelpRequest.status.in_(UNRESOLVED))
    rank = case(
        (HelpRequest.status == HelpStatus.OPEN.value, 0),
        (HelpRequest.status == HelpStatus.IN_PROGRESS.value, 1),
        else_=2,
    )
    rows = list(
        await db.scalars(
            query.order_by(rank, HelpRequest.created_at.desc(), HelpRequest.id).limit(TEAM_LIMIT)
        )
    )
    users = await _people(
        db, [u for r in rows for u in (r.raised_by_user_id, r.handled_by_user_id)]
    )
    out: list[TeamHelpRequestOut] = []
    for r in rows:
        mine = r.raised_by_user_id == viewer_id
        out.append(
            TeamHelpRequestOut(
                id=r.id,
                status=r.status,
                source=r.source,
                raised_by=person(users, r.raised_by_user_id),
                mine=mine,
                created_at=r.created_at,
                updated_at=r.updated_at,
                resolved_at=r.resolved_at,
                handled_by=person(users, r.handled_by_user_id),
                message=r.message if mine else None,
                note=r.note if mine else None,
            )
        )
    return out


def _inbox_fields(
    request: HelpRequest, team_name: str, users: dict[uuid.UUID, User]
) -> dict[str, Any]:
    return {
        "id": request.id,
        "status": request.status,
        "source": request.source,
        "team_id": request.team_id,
        "team_name": team_name,
        "raised_by": person(users, request.raised_by_user_id),
        "message": request.message,
        "created_at": request.created_at,
        "updated_at": request.updated_at,
        "assigned_at": request.assigned_at,
        "resolved_at": request.resolved_at,
        "handled_by": person(users, request.handled_by_user_id),
        "note": request.note,
        "doctor": doctor_summary(request.doctor_report),
        "redactions": request.redactions,
    }


async def inbox(
    db: AsyncSession, event_id: uuid.UUID, status: str | None
) -> tuple[dict[str, int], list[InboxItemOut]]:
    """Counts per status, and the requests (one status, or all): open first, then in
    progress, then resolved; newest first within each."""
    counts = {s.value: 0 for s in HelpStatus}
    for value, count in await db.execute(
        select(HelpRequest.status, func.count(HelpRequest.id))
        .where(HelpRequest.event_id == event_id)
        .group_by(HelpRequest.status)
    ):
        counts[value] = int(count)
    query = (
        select(HelpRequest, Team.name)
        .join(Team, Team.id == HelpRequest.team_id)
        .where(HelpRequest.event_id == event_id)
    )
    if status is not None:
        query = query.where(HelpRequest.status == status)
    # Open first, then in progress, then resolved; newest first within each. Sorted in SQL so
    # the limit never drops an open request in favour of a resolved one.
    rank = case(
        (HelpRequest.status == HelpStatus.OPEN.value, 0),
        (HelpRequest.status == HelpStatus.IN_PROGRESS.value, 1),
        else_=2,
    )
    rows: Sequence[Any] = (
        await db.execute(
            query.order_by(rank, HelpRequest.created_at.desc(), HelpRequest.id).limit(INBOX_LIMIT)
        )
    ).all()
    users = await _people(
        db, [u for r, _ in rows for u in (r.raised_by_user_id, r.handled_by_user_id)]
    )
    return counts, [InboxItemOut(**_inbox_fields(r, name, users)) for r, name in rows]


async def detail(db: AsyncSession, request: HelpRequest) -> HelpRequestDetailOut:
    team = await db.get(Team, request.team_id)
    users = await _people(db, (request.raised_by_user_id, request.handled_by_user_id))
    return HelpRequestDetailOut(
        **_inbox_fields(request, team.name if team else "", users),
        team_context=request.team_context,
        doctor_report=request.doctor_report,
    )
