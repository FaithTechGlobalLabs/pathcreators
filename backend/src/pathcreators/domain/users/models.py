"""Users, their sign-in identities and their granted roles (ADR-006, requirements §3).

A user is a PathCreators UUID. Email is an attribute, never the key: the
``(issuer, subject)`` pair lives in ``user_identities`` so another identity provider can
link to the same user later.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

# role_grants.event_id references events.id, so load that table wherever this one is used
# (the admin command imports only this module).
import pathcreators.domain.events.models  # noqa: F401
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

EMAIL_MAX_LENGTH = 320
DISPLAY_NAME_MAX_LENGTH = 100


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    """The address we write to: the most recently verified one."""
    display_name: Mapped[str] = mapped_column(String(DISPLAY_NAME_MAX_LENGTH))
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """A disabled user cannot sign in, and their sessions stop working."""
    credentials_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When a password reset link was used or the address's owner reclaimed the account
    (X-8). A Creator sign-in approved before then can't be collected any more."""

    identities: Mapped[list[UserIdentity]] = relationship(
        back_populates="user", cascade="all, delete-orphan", lazy="raise"
    )


class UserIdentity(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("issuer", "subject"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    issuer: Mapped[str] = mapped_column(String(100))
    """Who vouches for the identity, e.g. ``pathcreators:email``."""
    subject: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    """The issuer's stable id for the person (the normalised email for the email provider)."""
    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    """False for an account an admin created ahead of the first sign-in, and for one set up
    from an invite link that named no address (see ``email_vouched_via``)."""
    email_verified_via: Mapped[str | None] = mapped_column(String(16))
    """How the address was proven: ``email`` (a sign-in link or code reached it) or ``invite``
    (an organiser sent an invite link locked to this address). NULL before X-8."""
    email_vouched_via: Mapped[str | None] = mapped_column(String(16))
    """``invite``: an organiser let this person in with an invite link that did NOT name the
    address, so the address is unproven (``email_verified`` stays false). Enough to take part
    (register a team); never enough to trust the address. The first person to prove the
    address by email reclaims the account (``security/invites/reclaim.py``)."""
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="identities", lazy="raise")


class RoleGrant(UUIDPrimaryKey, Base):
    """A granted role: ``admin`` (platform-wide) or ``event-manager`` (platform or one event).

    ``event_id`` NULL means "every event". Deleting an event deletes the grants for it
    (E04.S2 added the foreign key).
    """

    __tablename__ = "role_grants"
    __table_args__ = (
        UniqueConstraint("user_id", "role", "event_id", postgresql_nulls_not_distinct=True),
        CheckConstraint("role IN ('admin', 'event-manager')", name="grantable_role"),
        CheckConstraint("role <> 'admin' OR event_id IS NULL", name="admin_is_platform_wide"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(32))
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
