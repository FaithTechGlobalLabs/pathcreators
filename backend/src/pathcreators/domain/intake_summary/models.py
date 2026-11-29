"""The intake reminder log (INT-05): one row per reminder a person was sent, so nobody gets
the same reminder twice.

A row is written *before* the email goes (status ``sending``, in its own committed
transaction), under a unique key on ``(event_id, user_id, days_before)``: two workers can't
both claim it, and a retry after a crash finds it. Once the email is accepted the row becomes
``sent``; if sending fails the row is deleted, so the next run tries again. A row left in
``sending`` (the worker died between claiming and sending) is never retried automatically:
at most once wins over at least once for an email. The audit log records each one.

Rows go with the event, team or person (``ON DELETE CASCADE``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams, users, events tables)
from pathcreators.db.base import Base, UUIDPrimaryKey


class ReminderStatus(StrEnum):
    SENDING = "sending"
    SENT = "sent"


class IntakeReminder(UUIDPrimaryKey, Base):
    __tablename__ = "intake_reminders"
    __table_args__ = (
        UniqueConstraint("event_id", "user_id", "days_before", name="uq_intake_reminders_once"),
        CheckConstraint("status IN ('sending', 'sent')", name="known_status"),
        CheckConstraint("days_before > 0", name="positive_days_before"),
        Index("ix_intake_reminders_team_id", "team_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    days_before: Mapped[int] = mapped_column(Integer)
    """Which reminder: 7 for "a week before", 2 for "two days before" (configurable)."""
    status: Mapped[str] = mapped_column(String(16), default=ReminderStatus.SENDING.value)
    missing: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list, server_default="{}")
    """The answers the reminder asked for (field names), for support questions."""
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
