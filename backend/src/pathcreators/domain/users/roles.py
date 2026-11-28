"""PathCreators roles (requirements-v2 §3).

Two kinds of role:

* **Granted roles**, stored in ``role_grants``: ``admin`` (platform-wide) and
  ``event-manager`` (platform-wide, or for one event). Granted with the management command
  (``python -m pathcreators.domain.users grant``).
* **Team roles**, per event: ``participant``, ``builder`` and ``leader``. They come from team
  membership (domain-teams, E04.S3), which registers an ``EventRoleSource`` (see
  ``pathcreators.security.auth.roles``). They are never stored here.

Every signed-in account is also a ``participant`` platform-wide: it may use the web
interface. Being a participant *of an event* still needs a team.

Values are kebab-case so the web app can use the same strings (nav ``roles`` hints).
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    PARTICIPANT = "participant"
    BUILDER = "builder"
    LEADER = "leader"
    EVENT_MANAGER = "event-manager"
    ADMIN = "admin"


GRANTABLE_ROLES: frozenset[Role] = frozenset({Role.ADMIN, Role.EVENT_MANAGER})
"""Roles stored in ``role_grants``."""

PLATFORM_ONLY_ROLES: frozenset[Role] = frozenset({Role.ADMIN})
"""Granted roles that cannot be limited to one event."""

TEAM_ROLES: frozenset[Role] = frozenset({Role.PARTICIPANT, Role.BUILDER, Role.LEADER})
"""Per-event roles that come from team membership."""

ROLE_LABELS: dict[Role, str] = {
    Role.PARTICIPANT: "Participant",
    Role.BUILDER: "Builder",
    Role.LEADER: "Team leader",
    Role.EVENT_MANAGER: "Event manager",
    Role.ADMIN: "FaithTech admin",
}


def implied_roles(roles: set[Role] | frozenset[Role]) -> frozenset[Role]:
    """Expand roles with what they imply: builders and leaders are participants, and an
    admin can do everything an event manager can."""
    expanded = set(roles)
    if expanded & {Role.BUILDER, Role.LEADER}:
        expanded.add(Role.PARTICIPANT)
    if Role.ADMIN in expanded:
        expanded.add(Role.EVENT_MANAGER)
    return frozenset(expanded)
