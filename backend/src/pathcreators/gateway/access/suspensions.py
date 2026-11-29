"""Suspend or restore AI access for one builder or a whole team (GW-08, E06.S4).

An event manager (of that event) or an admin can pause anyone at once, with an optional
reason, and undo it. Both gateways refuse a suspended builder or team with a 429 that Claude
Code shows straight away ("your AI access is paused by the event team"), from the access
pipeline's builder and team steps (``directory.py``).

A builder's suspension is for the whole event (``(event_id, user_id)``): leaving the team and
joining again, or joining another team of the event, doesn't escape it. A team's stays with
that team (see ``models.py``).

Each change is audited (``team.ai_suspended`` / ``team.ai_restored`` on the team,
``builder.ai_suspended`` / ``builder.ai_restored`` on the person) and emits
``access.suspended`` / ``access.restored`` (``{"event_id", "team_id", "user_id"}``, ``user_id``
null for a whole team) in the same transaction. The audit entry says whether a reason was
given, never its text: the reason lives only on the suspension row, and goes with it. The
gateway-core outbox subscriber turns it into a Redis invalidation, so every gateway replica
applies it at once; the caches' short lifetime is the fallback. Suspending what is already
suspended (or restoring what isn't) changes nothing and writes nothing.

Functions here never commit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.domain import audit
from pathcreators.domain.teams.models import Membership, Team
from pathcreators.domain.users.models import User
from pathcreators.gateway.access.models import REASON_MAX_LENGTH, AccessSuspension


class SuspensionError(ValueError):
    """``code`` and ``message`` go to the API as they are."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


def clean_reason(raw: str | None) -> str | None:
    text = " ".join((raw or "").split())
    if len(text) > REASON_MAX_LENGTH:
        raise SuspensionError(
            "reason_too_long", f"Keep the reason to {REASON_MAX_LENGTH} characters or fewer."
        )
    return text or None


async def _team_in_event(db: AsyncSession, event_id: uuid.UUID, team_id: uuid.UUID) -> Team:
    team = (
        await db.execute(
            select(Team).where(Team.id == team_id, Team.event_id == event_id).with_for_update()
        )
    ).scalar_one_or_none()
    if team is None:
        raise SuspensionError("team_not_found", "We can't find that team in this event.")
    return team


async def _membership(db: AsyncSession, team: Team, user_id: uuid.UUID) -> Membership:
    membership = (
        await db.execute(
            select(Membership).where(Membership.team_id == team.id, Membership.user_id == user_id)
        )
    ).scalar_one_or_none()
    if membership is None:
        raise SuspensionError(
            "member_not_found", f"That person isn't on {team.name} any more. Reload the page."
        )
    return membership


async def _current(
    db: AsyncSession, team: Team, user_id: uuid.UUID | None
) -> AccessSuspension | None:
    if user_id is None:
        query = select(AccessSuspension).where(
            AccessSuspension.team_id == team.id, AccessSuspension.user_id.is_(None)
        )
    else:
        query = select(AccessSuspension).where(
            AccessSuspension.event_id == team.event_id, AccessSuspension.user_id == user_id
        )
    return (await db.execute(query.with_for_update())).scalar_one_or_none()


async def _record(
    db: AsyncSession,
    team: Team,
    user_id: uuid.UUID | None,
    *,
    suspended: bool,
    actor_id: uuid.UUID,
    reason: str | None,
) -> None:
    verb = "ai_suspended" if suspended else "ai_restored"
    details: dict[str, object] = {"reason_given": reason is not None} if suspended else {}
    if user_id is None:
        await audit.record(
            db,
            actor=audit.Actor.user(actor_id),
            action=f"team.{verb}",
            target_type="team",
            target_id=team.id,
            event_id=team.event_id,
            team_id=team.id,
            details=details,
        )
    else:
        await audit.record(
            db,
            actor=audit.Actor.user(actor_id),
            action=f"builder.{verb}",
            target_type="user",
            target_id=user_id,
            event_id=team.event_id,
            team_id=team.id,
            details=details,
        )
    await outbox.emit(
        db,
        "access.suspended" if suspended else "access.restored",
        payload={"event_id": team.event_id, "team_id": team.id, "user_id": user_id},
        aggregate=("team_access", team.id),
        event_id=team.event_id,
        team_id=team.id,
    )


async def suspend(
    db: AsyncSession,
    *,
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    actor_id: uuid.UUID,
    reason: str | None = None,
) -> bool:
    """Suspend the team (``user_id`` None) or one of its members, for the whole event.
    ``False`` if they already were."""
    reason = clean_reason(reason)
    team = await _team_in_event(db, event_id, team_id)
    membership = None if user_id is None else await _membership(db, team, user_id)
    membership_id = None if membership is None else membership.id
    if await _current(db, team, user_id) is not None:
        return False
    db.add(
        AccessSuspension(
            event_id=team.event_id,
            team_id=team.id,
            membership_id=membership_id,
            user_id=user_id,
            reason=reason,
            suspended_by_user_id=actor_id,
        )
    )
    await _record(db, team, user_id, suspended=True, actor_id=actor_id, reason=reason)
    await db.flush()
    return True


async def restore(
    db: AsyncSession,
    *,
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    actor_id: uuid.UUID,
) -> bool:
    """Lift the team's (or one person's) suspension; the row, and its reason, are deleted.
    A person can be restored even after leaving the team. ``False`` if there was none."""
    team = await _team_in_event(db, event_id, team_id)
    found = await _current(db, team, user_id)
    if found is None:
        return False
    await db.execute(delete(AccessSuspension).where(AccessSuspension.id == found.id))
    await _record(db, team, user_id, suspended=False, actor_id=actor_id, reason=None)
    await db.flush()
    return True


# --- what managers see -------------------------------------------------------------------


@dataclass(frozen=True)
class SuspensionInfo:
    suspended_at: datetime
    suspended_by_name: str | None
    reason: str | None


@dataclass(frozen=True)
class MemberAccess:
    user_id: uuid.UUID
    display_name: str
    role: str
    is_builder: bool
    suspension: SuspensionInfo | None


@dataclass(frozen=True)
class TeamAccess:
    team_id: uuid.UUID
    name: str
    status: str
    suspension: SuspensionInfo | None
    members: list[MemberAccess]


@dataclass(frozen=True)
class OffTeamSuspension:
    """A suspended person who isn't on any team of the event right now (they left)."""

    user_id: uuid.UUID
    display_name: str
    team_id: uuid.UUID
    """The team they were on when suspended (restore goes through it)."""
    suspension: SuspensionInfo


@dataclass(frozen=True)
class EventAccess:
    teams: list[TeamAccess]
    off_team: list[OffTeamSuspension]


async def event_access(db: AsyncSession, event_id: uuid.UUID) -> EventAccess:
    """Every team of the event with its members and who is suspended, plus suspended people
    who are on no team now. Three queries."""
    teams = list(
        (await db.execute(select(Team).where(Team.event_id == event_id).order_by(Team.name)))
        .scalars()
        .all()
    )
    rows = (
        await db.execute(
            select(Membership, User.display_name)
            .join(User, User.id == Membership.user_id)
            .where(Membership.event_id == event_id)
            .order_by(Membership.role, User.display_name)
        )
    ).all()
    suspender = User.__table__.alias("suspender")
    person = User.__table__.alias("person")
    held = (
        await db.execute(
            select(AccessSuspension, suspender.c.display_name, person.c.display_name)
            .outerjoin(suspender, suspender.c.id == AccessSuspension.suspended_by_user_id)
            .outerjoin(person, person.c.id == AccessSuspension.user_id)
            .where(AccessSuspension.event_id == event_id)
        )
    ).all()
    by_team: dict[uuid.UUID, SuspensionInfo] = {}
    by_user: dict[uuid.UUID, tuple[AccessSuspension, str, SuspensionInfo]] = {}
    for suspension, by_name, person_name in held:
        info = SuspensionInfo(suspension.suspended_at, by_name, suspension.reason)
        if suspension.user_id is None:
            by_team[suspension.team_id] = info
        else:
            by_user[suspension.user_id] = (suspension, person_name or "", info)
    members: dict[uuid.UUID, list[MemberAccess]] = {}
    on_a_team: set[uuid.UUID] = set()
    for membership, display_name in rows:
        on_a_team.add(membership.user_id)
        found = by_user.get(membership.user_id)
        members.setdefault(membership.team_id, []).append(
            MemberAccess(
                user_id=membership.user_id,
                display_name=display_name,
                role=membership.role,
                is_builder=membership.is_builder,
                suspension=None if found is None else found[2],
            )
        )
    return EventAccess(
        teams=[
            TeamAccess(
                team_id=t.id,
                name=t.name,
                status=t.status,
                suspension=by_team.get(t.id),
                members=members.get(t.id, []),
            )
            for t in teams
        ],
        off_team=[
            OffTeamSuspension(user_id, name, row.team_id, info)
            for user_id, (row, name, info) in sorted(by_user.items(), key=lambda i: i[1][1])
            if user_id not in on_a_team
        ],
    )
