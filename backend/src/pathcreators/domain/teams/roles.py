"""Team roles for ``require_event_role`` (docs/engineering/auth.md, ``EventRoleSource``).

Being on a team for an event makes you a ``participant`` of it, and leading the team adds
``leader`` (requirements §3), whatever the team's status.

``builder`` is different: it is what the gateways, the installer and builder tokens check
(REG-03: "only builders can download the installer and receive a builder token"). So the
builder flag only becomes the ``builder`` role once an event manager has **approved** the team
(E05.S4). Until then a member marked as a builder is a ``participant`` here; the flag is shown
on the team page but grants nothing. Any later team role that unlocks gateway access must
follow the same rule.

A withdrawn team has no memberships, so it gives nobody a role.

Registered when the teams API module is imported (app start-up).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.teams.models import MemberRole, Membership, Team, TeamStatus
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.roles import register_event_role_source


def roles_of(membership: Membership | None, team_status: str | None) -> set[Role]:
    """Roles from one membership. ``builder`` only for an approved team (module docstring)."""
    if membership is None:
        return set()
    roles = {Role.PARTICIPANT}
    if membership.is_builder and team_status == TeamStatus.APPROVED.value:
        roles.add(Role.BUILDER)
    if membership.role == MemberRole.LEADER.value:
        roles.add(Role.LEADER)
    return roles


class MembershipRoles:
    """``EventRoleSource``: roles from the person's membership in the event (at most one)."""

    async def roles_for(
        self, db: AsyncSession, user_id: uuid.UUID, event_id: uuid.UUID
    ) -> set[Role]:
        row = (
            await db.execute(
                select(Membership, Team.status)
                .join(Team, Team.id == Membership.team_id)
                .where(Membership.event_id == event_id, Membership.user_id == user_id)
            )
        ).first()
        if row is None:
            return set()
        membership, status = row
        return roles_of(membership, status)


membership_roles = MembershipRoles()


def register() -> None:
    """Idempotent: registering the same source twice is a no-op."""
    register_event_role_source(membership_roles)


register()
