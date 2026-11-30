"""Builder tokens and device authorizations (E06.S1, INS-02, GW-01).

* ``builder_tokens``: one row per signed-in computer. Only the HMAC of the token is stored
  (``token_hash``, keyed with ``builder_token_pepper``). Each token is scoped to one builder,
  one team and one event; the composite foreign key to ``teams (id, event_id)`` keeps the
  event honest. A token works until ``expires_at`` (never later than the event's AI window
  close plus a grace period) unless ``revoked_at`` is set.
* ``device_authorizations``: one row per `creator login` (RFC 8628). The device code and user
  code are stored hashed. After approval the row records who approved it for which team; the
  token itself is only made when Creator next polls, so it is never stored in clear.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401 - teams and users must be loaded
from pathcreators.db.base import Base, UUIDPrimaryKey

CLIENT_NAME_MAX_LENGTH = 100
DEVICE_NAME_MAX_LENGTH = 100


class RevokedReason(StrEnum):
    SIGNED_OUT = "signed_out"
    """`creator logout` on that computer."""
    REPLACED = "replaced"
    """The builder signed in on more computers than allowed; the oldest token retired."""
    TEAM_REJECTED = "team_rejected"
    TEAM_WITHDRAWN = "team_withdrawn"
    MEMBER_LEFT = "member_left"
    MEMBER_REMOVED = "member_removed"
    NO_LONGER_BUILDER = "no_longer_builder"
    ADMIN = "admin"
    """Revoked by hand (``python -m pathcreators.security.device revoke``)."""
    EVENT_CLOSED = "event_closed"
    """The event's AI window closed (E13.S1's close job, ``gateway/window/close.py``)."""
    PASSWORD_RESET = "password_reset"  # noqa: S105 (a reason, not a secret)
    """A password reset link was used: every credential of the account ends (X-8)."""
    ACCOUNT_RECLAIMED = "account_reclaimed"
    """The owner of the address proved it by email and took back an account someone set up
    with an unlocked invite link (X-8, ``security/invites/reclaim.py``)."""


class AuthorizationStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    ISSUED = "issued"
    """Approved and the token was handed to Creator. The device code can't be used again."""


class BuilderToken(UUIDPrimaryKey, Base):
    __tablename__ = "builder_tokens"
    __table_args__ = (
        ForeignKeyConstraint(
            ["team_id", "event_id"],
            ["teams.id", "teams.event_id"],
            ondelete="CASCADE",
            name="fk_builder_tokens_team_event",
        ),
        CheckConstraint(
            "revoked_reason IN (" + ", ".join(f"'{r.value}'" for r in RevokedReason) + ")",
            name="known_revoked_reason",
        ),
        CheckConstraint("(revoked_at IS NULL) = (revoked_reason IS NULL)", name="revoked_why"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        Index(
            "ix_builder_tokens_live_by_builder",
            "user_id",
            "team_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_builder_tokens_team_id", "team_id"),
        Index("ix_builder_tokens_event_id", "event_id"),
    )

    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    """HMAC-SHA-256 of the token, keyed with ``builder_token_pepper``. Never the token."""
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    """The builder."""
    team_id: Mapped[uuid.UUID] = mapped_column()
    event_id: Mapped[uuid.UUID] = mapped_column()
    client_name: Mapped[str] = mapped_column(String(CLIENT_NAME_MAX_LENGTH))
    """What Creator said it was, e.g. ``Creator 0.3.0 on macOS (arm64)``."""
    device_name: Mapped[str | None] = mapped_column(String(DEVICE_NAME_MAX_LENGTH))
    """The computer's name as Creator reported it, so a builder can tell their sign-ins apart."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(32))


class DeviceAuthorization(UUIDPrimaryKey, Base):
    __tablename__ = "device_authorizations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["team_id", "event_id"],
            ["teams.id", "teams.event_id"],
            ondelete="CASCADE",
            name="fk_device_authorizations_team_event",
        ),
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s.value}'" for s in AuthorizationStatus) + ")",
            name="known_status",
        ),
        CheckConstraint(
            "status NOT IN ('approved', 'issued') OR "
            "(decided_by_user_id IS NOT NULL AND team_id IS NOT NULL)",
            name="approved_has_builder_and_team",
        ),
        CheckConstraint(
            "octet_length(device_code_hash) = 32 AND octet_length(user_code_hash) = 32",
            name="hash_lengths",
        ),
        CheckConstraint("interval_seconds BETWEEN 1 AND 120", name="sane_interval"),
        Index("ix_device_authorizations_expires_at", "expires_at"),
    )

    device_code_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    user_code_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    client_id: Mapped[str] = mapped_column(String(32))
    client_name: Mapped[str] = mapped_column(String(CLIENT_NAME_MAX_LENGTH))
    device_name: Mapped[str | None] = mapped_column(String(DEVICE_NAME_MAX_LENGTH))
    network_ref: Mapped[str | None] = mapped_column(String(32))
    """Keyed hash of the requesting IP (``tokens.network_ref``); never the address itself."""
    status: Mapped[str] = mapped_column(String(16), default=AuthorizationStatus.PENDING.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    interval_seconds: Mapped[int] = mapped_column(Integer)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    decided_session_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When the web session that approved or denied it started. The token endpoint refuses an
    approval from a session older than the account's ``credentials_reset_at`` (X-8)."""
    team_id: Mapped[uuid.UUID | None] = mapped_column()
    event_id: Mapped[uuid.UUID | None] = mapped_column()
    token_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("builder_tokens.id", ondelete="SET NULL")
    )
