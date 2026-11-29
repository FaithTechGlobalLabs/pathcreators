"""The close reminder log (CLS-04): one row per reminder a person was sent, so nobody gets the
same reminder twice.

A row is written *before* the email goes (status ``sending``, in its own committed
transaction), under a unique key on ``(event_id, user_id, hours_before, window_closes_at)``:
two workers can't both claim it, and a retry after a crash finds it. Once the email is accepted
the row becomes ``sent``; if sending fails the row is deleted, so the next run tries again. A
row left in ``sending`` (the worker died between claiming and sending) is never retried
automatically: at most once wins over at least once for an email. The audit log records each
one.

The closing time is in the key: if a manager extends AI access after a reminder went out, the
reminder due for the new time goes out once more, with the new time (the team page shows it
too). ``window_closes_at`` is the time the email announced.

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
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams, users, events tables)
from pathcreators.db.base import Base, UUIDPrimaryKey


class ReminderStatus(StrEnum):
    SENDING = "sending"
    SENT = "sent"


class CloseReminder(UUIDPrimaryKey, Base):
    __tablename__ = "event_close_reminders"
    __table_args__ = (
        UniqueConstraint(
            "event_id",
            "user_id",
            "hours_before",
            "window_closes_at",
            name="uq_event_close_reminders_once",
        ),
        CheckConstraint("status IN ('sending', 'sent')", name="known_status"),
        CheckConstraint("hours_before IN (24, 1)", name="known_reminder"),
        Index("ix_event_close_reminders_team_id", "team_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    hours_before: Mapped[int] = mapped_column(Integer)
    """Which reminder: 24 (the day before) or 1 (the last hour)."""
    window_closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """The closing time the email announced."""
    status: Mapped[str] = mapped_column(String(16), default=ReminderStatus.SENDING.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
