"""Teams, memberships and invites (requirements §9 ``Team`` and ``Membership``; REG-01 … REG-06).

The rules that must hold whatever code path or concurrent request writes these tables are
constraints here, not only checks in the service:

* **One team per person per event (REG-04).** ``memberships`` carries the team's ``event_id``
  (kept honest by a composite foreign key to ``teams (id, event_id)``) and is unique on
  ``(event_id, user_id)``.
* **One leader per team.** A partial unique index on ``memberships (team_id) WHERE role =
  'leader'``. ``teams.leader_user_id`` names the same person (requirements §9) and is changed
  in the same transaction; after a withdrawal it still records who led the team.
* **At most one live join link per team.** A partial unique index on ``team_invites
  (team_id) WHERE kind = 'link' AND revoked_at IS NULL``: making a new link revokes the old one.
* **Invite tokens are stored hashed** (``token_hash``, SHA-256 of a 256-bit random token).
  The token itself is shown once: in the invite email, or to the leader when they make a link.

Max team size and max teams per event are counted under a row lock (``service.py``): a
constraint can't count rows.

Leaving or being removed deletes the membership row (the audit log keeps the history). A
withdrawn team keeps its row, status ``withdrawn``, with no memberships, so its people are free
to join another team for the event.

**Approval (E05.S4, D-11).** An event manager approves or rejects a team (``decided_*``
columns record the latest decision), or the event approves teams as they register
(``events.auto_approve_teams``). A rejected team keeps its members, so the leader can read
why and the manager can still change their mind; it doesn't count towards the event's
``max_teams`` and gives nobody the builder role. A rejection always has a reason
(``approval.check_reason``; not a database constraint, so tools and other features' tests
can set a status directly).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

# teams.event_id references events.id and memberships.user_id references users.id: load those
# tables wherever these are used.
import pathcreators.domain.events.models
import pathcreators.domain.users.models  # noqa: F401
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey
from pathcreators.domain.users.models import EMAIL_MAX_LENGTH

TEAM_NAME_MAX_LENGTH = 80
DECISION_REASON_MAX_LENGTH = 500


class TeamStatus(StrEnum):
    PENDING = "pending"
    """Registered, waiting for an event manager's approval (REG-01; approval is E05)."""
    APPROVED = "approved"
    """An event manager approved it, or it was approved on registration (auto-approve)."""
    REJECTED = "rejected"
    """An event manager rejected it, with a reason. Members stay on it; no builder role."""
    WITHDRAWN = "withdrawn"
    """The leader withdrew the team before the event (REG-06)."""


class MemberRole(StrEnum):
    LEADER = "leader"
    MEMBER = "member"


class InviteKind(StrEnum):
    EMAIL = "email"
    """Sent to one address; works once, only for an account with that address."""
    LINK = "link"
    """A join link the leader shares; anyone signed in may use it until it expires or is
    replaced, while the team has room."""


class Team(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "teams"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
            name="known_status",
        ),
        CheckConstraint(
            "(status = 'withdrawn') = (withdrawn_at IS NOT NULL)", name="withdrawn_when"
        ),
        # The target of memberships' composite key, so a membership's event is its team's.
        UniqueConstraint("id", "event_id", name="uq_teams_id_event_id"),
        Index("ix_teams_event_id_status", "event_id", "status"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(TEAM_NAME_MAX_LENGTH))
    leader_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    """The team leader (REG-01, REG-05). Always the member whose role is ``leader``."""
    status: Mapped[str] = mapped_column(String(16), default=TeamStatus.PENDING.value)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When the latest approval or rejection happened (null while pending)."""
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    """The event manager who decided; null for auto-approval (or a deleted account)."""
    decision_reason: Mapped[str | None] = mapped_column(String(DECISION_REASON_MAX_LENGTH))
    """Why, in the manager's words: required for a rejection, optional for an approval. The
    leader reads it in their email and on the team page."""


class Membership(UUIDPrimaryKey, Base):
    __tablename__ = "memberships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["team_id", "event_id"],
            ["teams.id", "teams.event_id"],
            ondelete="CASCADE",
            name="fk_memberships_team_event",
        ),
        UniqueConstraint("event_id", "user_id", name="uq_memberships_event_id_user_id"),
        CheckConstraint("role IN ('leader', 'member')", name="known_role"),
        Index(
            "uq_memberships_one_leader",
            "team_id",
            unique=True,
            postgresql_where=text("role = 'leader'"),
        ),
        Index("ix_memberships_team_id", "team_id"),
        Index("ix_memberships_user_id", "user_id"),
    )

    team_id: Mapped[uuid.UUID] = mapped_column()
    event_id: Mapped[uuid.UUID] = mapped_column()
    """The team's event, repeated so one team per person per event is a unique key (REG-04)."""
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16), default=MemberRole.MEMBER.value)
    is_builder: Mapped[bool] = mapped_column(Boolean, default=False)
    """Builder (also uses Claude Code) or participant (web only) (REG-03)."""
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TeamInvite(UUIDPrimaryKey, Base):
    __tablename__ = "team_invites"
    __table_args__ = (
        CheckConstraint("kind IN ('email', 'link')", name="known_kind"),
        CheckConstraint("(kind = 'email') = (email IS NOT NULL)", name="email_only_for_email"),
        CheckConstraint("kind = 'email' OR used_at IS NULL", name="links_are_not_used_up"),
        Index(
            "uq_team_invites_one_live_link",
            "team_id",
            unique=True,
            postgresql_where=text("kind = 'link' AND revoked_at IS NULL"),
        ),
        Index("ix_team_invites_team_id", "team_id"),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    """SHA-256 of the token. The token is never stored."""
    email: Mapped[str | None] = mapped_column(String(EMAIL_MAX_LENGTH))
    """For email invites: the normalised address it was sent to, the only one that can use it."""
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Email invites only: when it was accepted. It can't be used again."""
    used_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
