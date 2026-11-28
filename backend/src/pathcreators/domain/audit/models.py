"""The audit log table (OPS-03, NFR-12, requirements §9 ``AuditEvent``).

Append-only: the migration that creates the table also adds triggers that refuse ``UPDATE``,
``DELETE`` and ``TRUNCATE``, so not even a bug in the app can rewrite history. The table has no
foreign keys on purpose: entries must outlive the user, event or team they mention.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, UUIDPrimaryKey

ACTION_MAX_LENGTH = 64
TARGET_TYPE_MAX_LENGTH = 32
TARGET_ID_MAX_LENGTH = 64
ACTOR_NAME_MAX_LENGTH = 64


class AuditEvent(UUIDPrimaryKey, Base):
    """One thing someone (or the system) did: who, when, what, and to what."""

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint("actor_type IN ('user', 'system')", name="actor_type"),
        CheckConstraint(
            "(actor_type = 'user' AND actor_user_id IS NOT NULL)"
            " OR (actor_type = 'system' AND actor_name IS NOT NULL)",
            name="actor_identified",
        ),
        Index("ix_audit_events_event_id_seq", "event_id", "seq"),
        Index("ix_audit_events_team_id_seq", "team_id", "seq"),
        Index("ix_audit_events_target", "target_type", "target_id"),
    )

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    """Insertion order. Newest first is ``ORDER BY seq DESC``; pages continue ``before`` a seq."""
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
    actor_type: Mapped[str] = mapped_column(String(16))
    """``user`` or ``system``."""
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column()
    """The user who acted. No foreign key: the entry outlives the account."""
    actor_name: Mapped[str | None] = mapped_column(String(ACTOR_NAME_MAX_LENGTH))
    """For system actions, which part of the system acted (``cli``, ``reconciler``...)."""
    action: Mapped[str] = mapped_column(String(ACTION_MAX_LENGTH))
    """Dotted, past tense: ``event.created``, ``role.granted``."""
    target_type: Mapped[str] = mapped_column(String(TARGET_TYPE_MAX_LENGTH))
    target_id: Mapped[str | None] = mapped_column(String(TARGET_ID_MAX_LENGTH))
    event_id: Mapped[uuid.UUID | None] = mapped_column()
    """The event this belongs to, if any, so managers can filter by event (OPS-03)."""
    team_id: Mapped[uuid.UUID | None] = mapped_column()
    """The team this belongs to, if any, so managers can filter by team (OPS-03)."""
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    """IDs and values only. ``record()`` strips secrets and email addresses."""
