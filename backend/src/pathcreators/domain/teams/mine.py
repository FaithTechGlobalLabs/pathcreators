"""The teams someone is on, as their "Your teams" list and home dashboard show them (X-10).

For each team: where its event is (``EventPhase``), the person's own intake (``MyIntake``,
"step N of M") and one ``NextAction``, the single thing the page offers as its primary button.
``my_teams`` reads everything in one statement; ``next_action`` and ``my_intake`` are pure, so
every rule is unit-tested without a database.

Order: live events first (the one ending soonest on top), then upcoming (soonest first), then
past (most recent first). A withdrawn team's members leave it, so it isn't listed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal

from sqlalchemy import and_, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import DeviceMatrix
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake.service import (
    OPEN_TEAM_STATUSES,
    IntakeStatus,
    missing_answers,
    status_of,
)
from pathcreators.domain.teams.models import MemberRole, Membership, Team, TeamStatus
from pathcreators.domain.teams.service import registration_open
from pathcreators.security.device.models import BuilderToken

BASE_REQUIRED = ("skill_level", "roles")
BUILDER_REQUIRED = ("device_os", "github_username")


class EventPhase(StrEnum):
    UPCOMING = "upcoming"
    """The event hasn't started."""
    LIVE = "live"
    """Between the event's start and end, or while AI access is extended past the end."""
    PAST = "past"
    """The event has ended."""


def phase_of(event: Event, now: datetime) -> EventPhase:
    """The one event-phase rule, the web app's ``eventPhase`` too (lib/status-labels.ts).

    AI access is a separate fact: closing it early never ends the event, and opening it early
    for set-up never starts it; only an extension past the end keeps the event live.
    """
    if now < event.starts_at:
        return EventPhase.UPCOMING
    if now < event.ends_at:
        return EventPhase.LIVE
    if event.window_opens_at <= now < event.window_closes_at:
        return EventPhase.LIVE
    return EventPhase.PAST


PHASE_RANK = {EventPhase.LIVE: 0, EventPhase.UPCOMING: 1, EventPhase.PAST: 2}


@dataclass(frozen=True)
class MyIntake:
    """The person's own intake, as progress through the answers they must give."""

    status: IntakeStatus
    step: int
    """The required answer they are on, 1-based (``steps`` once complete)."""
    steps: int
    """How many required answers they have: 2, or 4 for a builder (device and GitHub too)."""
    next_field: str | None
    """The first required answer still missing (the wizard's field name), or None."""
    editable: bool
    """Answers can still change: the event hasn't started and the team isn't withdrawn."""


def my_intake(
    intake: Intake | None,
    *,
    is_builder: bool,
    matrix: DeviceMatrix,
    team_status: str,
    event: Event,
    now: datetime,
) -> MyIntake:
    missing = missing_answers(intake, is_builder=is_builder, matrix=matrix)
    required = list(BASE_REQUIRED) + (list(BUILDER_REQUIRED) if is_builder else [])
    # A participant's device that left the matrix must be picked again (or cleared): one more.
    required += [f for f in missing if f not in required]
    answered = len(required) - len(missing)
    return MyIntake(
        status=status_of(intake, is_builder=is_builder, matrix=matrix),
        step=min(answered + 1, len(required)),
        steps=len(required),
        next_field=missing[0] if missing else None,
        editable=team_status in OPEN_TEAM_STATUSES and registration_open(event, now),
    )


ActionKind = Literal[
    "start_intake",
    "continue_intake",
    "await_approval",
    "see_decision",
    "connect_creator",
    "open_team",
    "get_ready",
    "view_team",
]


@dataclass(frozen=True)
class NextAction:
    kind: ActionKind
    label: str
    href: str


def next_action(
    *,
    team_id: uuid.UUID,
    team_status: str,
    phase: EventPhase,
    is_leader: bool,
    is_builder: bool,
    intake: MyIntake,
    signed_in: bool,
) -> NextAction:
    """The one thing to do next for this team, most pressing first:

    1. a withdrawn team, or a past event: look back at the team;
    2. a rejected team: the leader reads why (the decision is on the team page);
    3. an intake still open for changes and not complete: start or finish it;
    4. a pending team: wait for the event manager's approval;
    5. a live event, for a builder who hasn't signed in with Creator: connect it;
    6. a live event: open the team page; an upcoming one: get ready.
    """
    team = f"/teams/{team_id}"
    if team_status == TeamStatus.WITHDRAWN.value or phase is EventPhase.PAST:
        return NextAction("view_team", "View your team", team)
    if team_status == TeamStatus.REJECTED.value:
        if is_leader:
            return NextAction(
                "see_decision", "See why your team wasn't approved", f"{team}#approval"
            )
        return NextAction("view_team", "View your team", team)
    if intake.editable and intake.status is not IntakeStatus.COMPLETE:
        if intake.status is IntakeStatus.NOT_STARTED:
            return NextAction("start_intake", "Start your intake", f"{team}/intake")
        return NextAction(
            "continue_intake",
            f"Finish your intake (step {intake.step} of {intake.steps})",
            f"{team}/intake",
        )
    if team_status == TeamStatus.PENDING.value:
        return NextAction("await_approval", "Waiting for approval", f"{team}#approval")
    if phase is EventPhase.LIVE:
        if is_builder and not signed_in:
            return NextAction(
                "connect_creator", "Connect Creator on your laptop", f"{team}#install-claude"
            )
        return NextAction("open_team", "Open your team page", team)
    return NextAction("get_ready", "Get ready for the event", team)


@dataclass(frozen=True)
class MyTeam:
    team: Team
    event: Event
    role: MemberRole
    is_builder: bool
    phase: EventPhase
    intake: MyIntake
    signed_in: bool
    """A live builder token of this person's for this team: Creator is connected."""
    next_action: NextAction


def _sort_key(item: MyTeam) -> tuple[int, float, str]:
    if item.phase is EventPhase.LIVE:
        moment = item.event.ends_at.timestamp()
    elif item.phase is EventPhase.UPCOMING:
        moment = item.event.starts_at.timestamp()
    else:
        moment = -item.event.ends_at.timestamp()  # most recent first
    return PHASE_RANK[item.phase], moment, item.team.name


async def my_teams(
    db: AsyncSession, user_id: uuid.UUID, *, matrix: DeviceMatrix, now: datetime
) -> list[MyTeam]:
    """Every team ``user_id`` is on, in one statement, live first (module docstring)."""
    signed_in = exists().where(
        and_(
            BuilderToken.team_id == Team.id,
            BuilderToken.user_id == user_id,
            BuilderToken.revoked_at.is_(None),
            BuilderToken.expires_at > now,
        )
    )
    rows = await db.execute(
        select(Team, Event, Membership, Intake, signed_in.label("signed_in"))
        .join(Membership, Membership.team_id == Team.id)
        .join(Event, Event.id == Team.event_id)
        .outerjoin(Intake, Intake.membership_id == Membership.id)
        .where(Membership.user_id == user_id)
    )
    out: list[MyTeam] = []
    for team, event, membership, intake, is_signed_in in rows.all():
        phase = phase_of(event, now)
        mine = my_intake(
            intake,
            is_builder=membership.is_builder,
            matrix=matrix,
            team_status=team.status,
            event=event,
            now=now,
        )
        role = MemberRole(membership.role)
        out.append(
            MyTeam(
                team=team,
                event=event,
                role=role,
                is_builder=membership.is_builder,
                phase=phase,
                intake=mine,
                signed_in=bool(is_signed_in),
                next_action=next_action(
                    team_id=team.id,
                    team_status=team.status,
                    phase=phase,
                    is_leader=role is MemberRole.LEADER,
                    is_builder=membership.is_builder,
                    intake=mine,
                    signed_in=bool(is_signed_in),
                ),
            )
        )
    out.sort(key=_sort_key)
    return out
