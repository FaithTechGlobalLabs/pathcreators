"""``invite_links``: single-use links that set up an account or set a new password.

Only a keyed hash of the token is stored (HMAC-SHA-256 with ``magic_link_secret``, like the
sign-in links), never the token. A link is used by one conditional ``UPDATE … RETURNING``,
so two people opening it at once can't both use it.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

# event_id references events.id: load that table wherever this one is used (the CLI).
import pathcreators.domain.events.models  # noqa: F401
from pathcreators.db.base import Base, UUIDPrimaryKey
from pathcreators.domain.users.models import EMAIL_MAX_LENGTH


class InvitePurpose(StrEnum):
    SETUP = "setup"
    """Set up a new account (name, email, password)."""
    RESET = "reset"
    """Choose a new password for an existing account (``email`` names it)."""


class InviteRole(StrEnum):
    """What a setup link grants. Never ``admin``: the database refuses it too."""

    PARTICIPANT = "participant"
    EVENT_MANAGER = "event-manager"


class InviteLink(UUIDPrimaryKey, Base):
    __tablename__ = "invite_links"
    __table_args__ = (
        CheckConstraint("purpose IN ('setup', 'reset')", name="purpose_known"),
        CheckConstraint(
            "(purpose = 'setup' AND role IN ('participant', 'event-manager')) "
            "OR (purpose = 'reset' AND role IS NULL AND email IS NOT NULL)",
            name="role_matches_purpose",
        ),
    )

    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    purpose: Mapped[str] = mapped_column(String(16))
    role: Mapped[str | None] = mapped_column(String(32))
    """``participant`` or ``event-manager`` for a setup link; NULL for a reset link."""
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    """The event the link is for: event-manager is granted for this event only (NULL: every
    event); a participant link is listed for that event's managers."""
    email: Mapped[str | None] = mapped_column(String(EMAIL_MAX_LENGTH))
    """If set, the link only works for this address (the form locks to it)."""
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    """NULL when made with the admin command (or the maker's account was deleted)."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Tries refused because the address already had an account (or didn't match a locked
    link). At ``MAX_FAILED_ACCEPTS`` the link is revoked."""
