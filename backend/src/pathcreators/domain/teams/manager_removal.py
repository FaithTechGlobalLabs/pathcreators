"""An event manager removes someone from a team, at any time (E14.S6 R-15).

A leader can only remove members until the event starts (REG-02). Once it has started, someone
who joined through a leaked join link, or who has to leave for a code-of-conduct reason, could
otherwise keep their repository push, their deploy credential and their builder tokens for the
whole event. This is the manager's way to take them off the team.

It goes through the same path as a leader's removal: the membership row is deleted, the action
is audited, and ``team.member_removed`` goes to the outbox. That event revokes the person's
builder tokens (``security/device/subscribers.py``) and takes their repository access
(``team_repos/subscribers.py``, which also rotates the deploy credential). The team's live
invites are revoked too, so the person can't use them to come back before the event starts.
The leader can't be removed this way: hand leadership over first, or withdraw the team.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.teams.approval import clean_reason
from pathcreators.domain.teams.decisions import emit_team_event
from pathcreators.domain.teams.models import (
    DECISION_REASON_MAX_LENGTH,
    MemberRole,
    TeamInvite,
    TeamStatus,
)
from pathcreators.domain.teams.service import TeamError, get_team, membership_of
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.roles import Principal

MIN_REASON_LENGTH = 10
"""A sentence for the audit log: why this person was taken off the team."""


async def remove_member_as_manager(
    db: AsyncSession,
    team_id: uuid.UUID,
    *,
    target_user_id: uuid.UUID,
    principal: Principal,
    reason: str | None,
    now: datetime,
) -> bool:
    """Take ``target_user_id`` off the team as an event manager of its event (or an admin).
    Returns whether they were a builder. Does not commit.

    Strangers get ``not_found`` whether or not the team exists; the team's own members get
    ``forbidden``."""
    team = await get_team(db, team_id, for_update=True)
    if team is None:
        raise TeamError("not_found", "We can't find that team.")
    if not await principal.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        if await membership_of(db, team.id, principal.user_id) is not None:
            raise TeamError(
                "forbidden", "Only an event manager can remove people from a team this way."
            )
        raise TeamError("not_found", "We can't find that team.")
    if team.status == TeamStatus.WITHDRAWN.value:
        raise TeamError("team_withdrawn", "This team has been withdrawn.")
    clean = clean_reason(reason)
    if clean is None or len(clean) < MIN_REASON_LENGTH:
        raise TeamError(
            "reason_required", "Say why, in a sentence. It goes in the event's audit log."
        )
    if len(clean) > DECISION_REASON_MAX_LENGTH:
        raise TeamError(
            "reason_too_long",
            f"Keep the reason to {DECISION_REASON_MAX_LENGTH} characters or fewer.",
        )
    target = await membership_of(db, team.id, target_user_id)
    if target is None:
        raise TeamError("not_found", "That person isn't on this team.")
    if target.role == MemberRole.LEADER.value:
        raise TeamError(
            "leader_cannot_leave",
            "The team leader can't be removed. Ask them to hand leadership to someone else "
            "first, or withdraw the team.",
        )
    was_builder = target.is_builder
    await db.delete(target)
    revoked = (
        (
            await db.execute(
                update(TeamInvite)
                .where(TeamInvite.team_id == team.id, TeamInvite.revoked_at.is_(None))
                .values(revoked_at=now)
                .returning(TeamInvite.id)
            )
        )
        .scalars()
        .all()
    )
    await audit.record(
        db,
        actor=audit.Actor.user(principal.user_id),
        action="team.member_removed",
        target_type="user",
        target_id=target_user_id,
        event_id=team.event_id,
        team_id=team.id,
        details={
            "was_builder": was_builder,
            "by": "event_manager",
            "reason": clean,
            "revoked_invite_ids": list(revoked),
        },
    )
    await emit_team_event(
        db,
        "team.member_removed",
        team,
        {"user_id": target_user_id, "was_builder": was_builder},
    )
    await db.flush()
    return was_builder
