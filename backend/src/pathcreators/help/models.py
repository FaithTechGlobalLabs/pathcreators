"""HelpRequest (requirements §9): a member asks the event's managers for help (TBX-04).

* ``team_context`` is a snapshot of the team, the event and where the team's hosting space,
  repository and app were when the request was made (``context.py``), so the manager sees what
  the member saw even if it has changed since.
* ``doctor_report`` is ``creator doctor --json`` as Creator sent it with ``--send`` (INS-10),
  after the server checked its shape, capped its size and removed anything that looked like a
  secret (``redaction.py``). ``redactions`` counts what was removed (message included).
* ``handled_by_user_id`` is the manager it is assigned to. ``note`` is the manager's short
  note, which the member sees on the team page.

Deleting the person who asked deletes their requests (``CASCADE``); deleting the manager
keeps the request, unassigned (``SET NULL``). Retention: ``personal_data.py``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models
import pathcreators.domain.users.models  # noqa: F401  (users table)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

MESSAGE_MAX_LENGTH = 2000
NOTE_MAX_LENGTH = 500


class HelpStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"


class HelpSource(StrEnum):
    WEB = "web"
    """The Get help button on the team page."""
    CREATOR = "creator"
    """``creator doctor --send``."""


def _in(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(v.value) for v in values)})"


class HelpRequest(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "help_requests"
    __table_args__ = (
        CheckConstraint(_in("status", HelpStatus), name="known_status"),
        CheckConstraint(_in("source", HelpSource), name="known_source"),
        CheckConstraint(
            f"message IS NULL OR char_length(message) <= {MESSAGE_MAX_LENGTH}",
            name="message_length",
        ),
        CheckConstraint("redactions >= 0", name="redactions_not_negative"),
        CheckConstraint(
            "(status = 'resolved') = (resolved_at IS NOT NULL)", name="resolved_has_time"
        ),
        Index("ix_help_requests_event_id_status", "event_id", "status"),
        Index("ix_help_requests_raised_by_user_id_created_at", "raised_by_user_id", "created_at"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), index=True
    )
    raised_by_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(16))
    message: Mapped[str | None] = mapped_column(Text)
    team_context: Mapped[dict[str, Any]] = mapped_column(JSONB)
    doctor_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    redactions: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(
        String(16), default=HelpStatus.OPEN.value, server_default=HelpStatus.OPEN.value
    )
    handled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(NOTE_MAX_LENGTH))
