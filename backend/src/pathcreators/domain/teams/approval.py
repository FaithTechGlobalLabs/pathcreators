"""Team approval (E05.S4, D-11): an event manager approves or rejects a team, or the event
approves teams as they register. Every decision is audited and emits a domain event in the
same transaction (``pathcreators.outbox``), which later stories react to:

==================  =========================================================================
``team.approved``   E06 (builder tokens, gateway quotas) and E07 (namespace, database)
``team.rejected``   the same, to take back anything an earlier approval gave
``team.withdrawn``  the same, after the leader withdraws the team (``service.withdraw_team``)
==================  =========================================================================

Payloads hold IDs only, so E06 can grant and revoke from the outbox alone: ``team_id``,
``event_id``, ``team_status``, ``previous_status`` and, for decisions, ``mode`` (``manual`` /
``auto``), ``decided_by_user_id`` and a snapshot of ``member_user_ids`` and
``builder_user_ids``. Membership changes emit ``team.member_left``, ``team.member_removed``
and ``team.builder_changed`` (``service.py``). Events of one team reach each subscriber in
order (aggregate ``("team", team_id)``).

**Rules**

* Event managers of the team's event, and admins, decide. Anyone else gets ``not_found``
  (strangers) or ``forbidden`` (the team's own members), as the rest of the teams API does.
* Decisions are open until the event ends: a late approval on the night is normal.
* ``pending`` or ``rejected`` → ``approved``, only while fewer than ``max_teams`` teams are
  approved (counted under the event's row lock, so two managers approving the last place at
  once can't both get it).
* ``pending`` or ``approved`` → ``rejected``, always with a reason. Rejecting an approved team
  takes the builder role back (``roles.py`` only grants it to approved teams).
* A rejected team takes no new members: invites, join links and joins answer
  ``team_rejected`` until it is approved again. Its members can still leave, and the leader
  can withdraw it.
* Withdrawn teams can't change.
* Auto-approval (``events.auto_approve_teams``) happens only at registration: switching it on
  leaves teams that are already waiting for a manager. Registration already refuses teams
  beyond ``max_teams``, and the approved count is checked again here.

**Locks.** A decision locks the event row, then the team row. Registration locks the event row
first too, and every other team change locks only the team row, so no two requests ever wait
on each other in a circle.

Functions here never commit; the API commits, then sends the leader's email and triggers
dispatch.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.decisions import Mode, approved_count, emit_decision
from pathcreators.domain.teams.models import (
    DECISION_REASON_MAX_LENGTH,
    Membership,
    Team,
    TeamStatus,
)
from pathcreators.domain.teams.service import TeamError, get_team, membership_of
from pathcreators.domain.users.models import User
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.roles import Principal

MIN_REJECT_REASON_LENGTH = 10


class Decision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


@dataclass(frozen=True)
class Decided:
    team: Team
    event: Event
    previous_status: TeamStatus
    leader_email: str
    """For the notification only; never logged or audited."""


def clean_reason(raw: str | None) -> str | None:
    """Control characters become spaces, runs of spaces collapse; empty means none. Line
    breaks are kept: a reason can be a short list."""
    if raw is None:
        return None
    lines = (
        " ".join("".join(c if c.isprintable() else " " for c in line).split())
        for line in raw.splitlines()
    )
    text = "\n".join(line for line in lines if line)
    return text or None


def check_reason(raw: str | None, decision: Decision) -> str | None:
    reason = clean_reason(raw)
    if decision is Decision.REJECT and (reason is None or len(reason) < MIN_REJECT_REASON_LENGTH):
        raise TeamError(
            "reason_required",
            "Tell the team leader why, in a sentence, so they know what to fix. "
            "They'll get it by email.",
        )
    if reason is not None and len(reason) > DECISION_REASON_MAX_LENGTH:
        raise TeamError(
            "reason_too_long",
            f"Keep the reason to {DECISION_REASON_MAX_LENGTH} characters or fewer.",
        )
    return reason


async def _lock_event(db: AsyncSession, event_id: uuid.UUID) -> Event:
    event = (
        await db.execute(
            select(Event)
            .where(Event.id == event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if event is None:  # pragma: no cover - teams cascade with their event
        raise TeamError("not_found", "We can't find that team.")
    return event


async def check_can_decide(db: AsyncSession, team: Team, principal: Principal) -> None:
    """Event managers of the team's event and admins. Others: 404, or 403 for its members."""
    if await principal.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        return
    if await membership_of(db, team.id, principal.user_id) is not None:
        raise TeamError(
            "forbidden", "Only an event manager can approve or reject teams for this event."
        )
    raise TeamError("not_found", "We can't find that team.")


async def decide(
    db: AsyncSession,
    team_id: uuid.UUID,
    decision: Decision,
    *,
    principal: Principal,
    reason: str | None,
    now: datetime,
) -> Decided:
    """Approve or reject a team as an event manager. Does not commit."""
    found = await get_team(db, team_id)
    if found is None:
        raise TeamError("not_found", "We can't find that team.")
    await check_can_decide(db, found, principal)
    clean = check_reason(reason, decision)
    event = await _lock_event(db, found.event_id)
    team = await get_team(db, team_id, for_update=True)
    if team is None:  # pragma: no cover - deleted with its event in between
        raise TeamError("not_found", "We can't find that team.")
    previous = TeamStatus(team.status)
    if previous is TeamStatus.WITHDRAWN:
        raise TeamError(
            "team_withdrawn", "This team was withdrawn, so it can't be approved or rejected."
        )
    if now >= event.ends_at:
        raise TeamError(
            "event_ended", f"{event.name} has ended, so teams can't be approved or rejected."
        )
    target = TeamStatus.APPROVED if decision is Decision.APPROVE else TeamStatus.REJECTED
    if previous is target:
        raise TeamError(f"already_{target.value}", f"{team.name} is already {target.value}.")
    if target is TeamStatus.APPROVED and (
        await approved_count(db, event.id, excluding=team.id) >= event.max_teams
    ):
        raise TeamError(
            "event_full",
            f"{event.name} already has as many approved teams as it can take "
            f"({event.max_teams}). Reject one, or raise the event's team limit, then approve "
            "this one.",
        )
    team.status = target.value
    team.decided_at = now
    team.decided_by_user_id = principal.user_id
    team.decision_reason = clean
    action = f"team.{target.value}"
    await audit.record(
        db,
        actor=audit.Actor.user(principal.user_id),
        action=action,
        target_type="team",
        target_id=team.id,
        event_id=team.event_id,
        team_id=team.id,
        details={"previous_status": previous.value, "mode": Mode.MANUAL, "reason": clean},
    )
    await emit_decision(db, team, previous.value, Mode.MANUAL, principal.user_id)
    await db.flush()
    leader = await db.get(User, team.leader_user_id)
    return Decided(
        team=team,
        event=event,
        previous_status=previous,
        leader_email=leader.email if leader else "",
    )


# --- the event's team list -----------------------------------------------------------------


@dataclass(frozen=True)
class EventTeamRow:
    team: Team
    leader_name: str
    members: int
    builders: int
    decided_by_name: str | None


STATUS_ORDER = {
    TeamStatus.PENDING.value: 0,
    TeamStatus.APPROVED.value: 1,
    TeamStatus.REJECTED.value: 2,
    TeamStatus.WITHDRAWN.value: 3,
}


async def event_teams(
    db: AsyncSession, event_id: uuid.UUID, *, team_id: uuid.UUID | None = None
) -> list[EventTeamRow]:
    """Every team registered for the event (or just ``team_id``): waiting first, then
    approved, rejected and withdrawn, oldest first within each. One query."""
    counts = (
        select(
            Membership.team_id,
            func.count().label("members"),
            func.count().filter(Membership.is_builder).label("builders"),
        )
        .where(Membership.event_id == event_id)
        .group_by(Membership.team_id)
        .subquery()
    )
    leader = select(User.id, User.display_name).subquery("leader")
    decider = select(User.id, User.display_name).subquery("decider")
    rows = await db.execute(
        select(
            Team,
            leader.c.display_name,
            func.coalesce(counts.c.members, 0),
            func.coalesce(counts.c.builders, 0),
            decider.c.display_name,
        )
        .join(leader, leader.c.id == Team.leader_user_id)
        .outerjoin(counts, counts.c.team_id == Team.id)
        .outerjoin(decider, decider.c.id == Team.decided_by_user_id)
        .where(Team.event_id == event_id, true() if team_id is None else Team.id == team_id)
        .order_by(Team.created_at, Team.name)
    )
    out = [
        EventTeamRow(
            team=team,
            leader_name=leader_name,
            members=int(members),
            builders=int(builders),
            decided_by_name=decided_by,
        )
        for team, leader_name, members, builders, decided_by in rows.all()
    ]
    out.sort(key=lambda r: STATUS_ORDER.get(r.team.status, 9))  # stable: keeps oldest first
    return out
