"""Sign-in challenges (one per email sent) and server-side sessions.

Neither table holds a usable secret: link tokens and codes are stored as HMAC-SHA-256
(keyed with ``magic_link_secret``), session tokens as SHA-256.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, UUIDPrimaryKey
from pathcreators.domain.users.models import EMAIL_MAX_LENGTH


class SignInChallenge(UUIDPrimaryKey, Base):
    """One sign-in email: a link token and a code. Using either one closes both."""

    __tablename__ = "auth_sign_in_challenges"
    __table_args__ = (Index("ix_auth_sign_in_challenges_email_created_at", "email", "created_at"),)

    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    link_token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    code_hash: Mapped[bytes] = mapped_column(LargeBinary(32))
    next_path: Mapped[str | None] = mapped_column(String(512))
    requester_ref: Mapped[str] = mapped_column(String(32))
    """Keyed hash of the requesting IP. A new email only replaces earlier ones from the same
    requester, so someone else asking for emails can't cancel yours."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    """Wrong codes compared against this email. At the limit its code stops working; its
    link does not."""
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(String(32))
    """``used``, ``superseded`` (a newer email from the same requester) or ``signed_in``
    (the address signed in with another email)."""


class AuthSession(UUIDPrimaryKey, Base):
    """A signed-in browser. The browser holds only the opaque token."""

    __tablename__ = "auth_sessions"

    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    issuer: Mapped[str] = mapped_column(String(100))
    """How the person proved who they are, e.g. ``pathcreators:email`` or ``pathcreators:dev``."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    """The absolute lifetime. The idle lifetime is checked against ``last_seen_at``."""
