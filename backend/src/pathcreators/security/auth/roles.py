"""Who someone is to PathCreators: the signed-in ``Principal`` and per-event roles.

Team roles (``participant``, ``builder``, ``leader``) belong to team membership, which a
later story owns (domain-teams, E04.S3). It plugs in here without editing this file::

    # backend/src/pathcreators/domain/teams/roles.py
    from pathcreators.security.auth.roles import register_event_role_source

    class MembershipRoles:
        async def roles_for(self, db, user_id, event_id) -> set[Role]:
            ...  # {Role.LEADER} / {Role.BUILDER} / {Role.PARTICIPANT}

    register_event_role_source(MembershipRoles())

Import that module from the teams API module so it registers when the app starts.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.users.roles import Role, implied_roles
from pathcreators.domain.users.service import Grant


class EventRoleSource(Protocol):
    async def roles_for(
        self, db: AsyncSession, user_id: uuid.UUID, event_id: uuid.UUID
    ) -> set[Role]: ...


_sources: list[EventRoleSource] = []


def register_event_role_source(source: EventRoleSource) -> None:
    """Add a source of per-event roles. Registering the same object twice is a no-op."""
    if not any(existing is source for existing in _sources):
        _sources.append(source)


def unregister_event_role_source(source: EventRoleSource) -> None:
    _sources[:] = [s for s in _sources if s is not source]


@dataclass(frozen=True)
class Principal:
    """The signed-in person for this request."""

    user_id: uuid.UUID
    email: str
    display_name: str
    session_id: uuid.UUID
    issuer: str
    grants: tuple[Grant, ...]

    @property
    def roles(self) -> frozenset[Role]:
        """Platform-wide roles: everyone is a participant (may use the web app), plus any
        role granted for every event, plus what those imply."""
        granted = {g.role for g in self.grants if g.event_id is None}
        return implied_roles({Role.PARTICIPANT, *granted})

    def has_role(self, *roles: Role) -> bool:
        """Has any of ``roles`` platform-wide. Admins pass every check."""
        mine = self.roles
        return Role.ADMIN in mine or any(r in mine for r in roles)

    async def roles_in_event(self, db: AsyncSession, event_id: uuid.UUID) -> frozenset[Role]:
        """Roles for one event: granted ones (platform-wide or for this event) plus team roles
        from every registered ``EventRoleSource``."""
        found: set[Role] = {
            g.role for g in self.grants if g.event_id is None or g.event_id == event_id
        }
        for source in _sources:
            found |= await source.roles_for(db, self.user_id, event_id)
        return implied_roles(found)

    async def has_event_role(self, db: AsyncSession, event_id: uuid.UUID, *roles: Role) -> bool:
        mine = await self.roles_in_event(db, event_id)
        return Role.ADMIN in mine or any(r in mine for r in roles)
