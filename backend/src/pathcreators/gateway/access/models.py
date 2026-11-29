"""Suspended AI access (GW-08, E06.S4): one row per suspended team or builder.

* **A whole team**: ``user_id`` and ``membership_id`` are null. Every builder on that team is
  refused ("your team's AI access is paused"). It stays with the team: a leader who withdraws
  and registers a new team (with ``auto_approve_teams`` it is approved at once) starts a team
  that isn't suspended, and a manager suspends that one too if needed.
* **One builder**: keyed on ``(event_id, user_id)``, so leaving the team and joining it again,
  or joining another team of the same event, doesn't escape it. It never follows the person to
  another event. ``team_id`` and ``membership_id`` only record where it was applied
  (``membership_id`` becomes null when they leave).

Restoring deletes the row, and with it the reason. The audit log keeps who and when, and
whether a reason was given, never its text (the reason is free text about a person; see
``personal_data.py`` for export, erasure and retention). At most one row per team and one per
person per event (partial unique indexes). The gateways read it in the builder and team steps
of the access pipeline (``directory.py``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

# The foreign keys point at these tables: load them wherever this model is used.
import pathcreators.domain.events.models
import pathcreators.domain.teams.models
import pathcreators.domain.users.models  # noqa: F401
from pathcreators.db.base import Base, UUIDPrimaryKey

REASON_MAX_LENGTH = 500


class AccessSuspension(UUIDPrimaryKey, Base):
    __tablename__ = "access_suspensions"
    __table_args__ = (
        CheckConstraint(
            "membership_id IS NULL OR user_id IS NOT NULL", name="membership_is_a_builder"
        ),
        Index(
            "uq_access_suspensions_team",
            "team_id",
            unique=True,
            postgresql_where=text("user_id IS NULL"),
        ),
        Index(
            "uq_access_suspensions_event_user",
            "event_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index("ix_access_suspensions_event_id", "event_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    """The suspended team, or the team a builder was on when suspended."""
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    """The suspended builder, for the whole event; null for a whole team."""
    membership_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    """The membership it was applied to; null for a whole team, or once they left that team."""
    reason: Mapped[str | None] = mapped_column(String(REASON_MAX_LENGTH))
    """Optional, in the manager's words. Shown to the event's managers only; deleted on restore,
    account deletion, and 30 days after the event (``personal_data.py``)."""
    suspended_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    suspended_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
