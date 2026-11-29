"""The record of each event's access cut-off (E13.S1, CLS-01, CLS-03).

* ``access_closures``: one row per close of an event's AI window, keyed on
  ``(event_id, window_closes_at)``. The close job (``close.py``) writes it once the window
  has been closed (at its time, or early) for longer than the builder-token grace period, in
  the same transaction as the token revocations, its audit
  entry and the ``event.access_closed`` domain event. The unique key is what makes the job
  safe to re-run: a close is handled once. Extending the window after a close moves
  ``window_closes_at``, so the next close is a new row.
* ``closed_builder_tokens``: which builder tokens a close revoked. The gateways read it
  (``closed.py``) so that a revoked token still answers "event closed" (429, no retry) instead
  of "sign in again" (401), and, once the window is extended again, tells the builder to run
  ``creator login``: revoked tokens never come back (E06.S1).

The gateways decide "closed" from the event's window itself (``source.py``), so access ends on
the second whether or not the job has run yet. These rows record that the cut-off was applied.
Rows go with their event, and a token's row with the token (``ON DELETE CASCADE``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

# The foreign keys point at these tables: load them wherever this model is used.
import pathcreators.domain.events.models
import pathcreators.security.device.models  # noqa: F401
from pathcreators.db.base import Base, UUIDPrimaryKey


class AccessClosure(UUIDPrimaryKey, Base):
    __tablename__ = "access_closures"
    __table_args__ = (
        UniqueConstraint("event_id", "window_closes_at", name="uq_access_closures_once"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    window_closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """The close this row handled: the event's ``window_closes_at`` when the job ran."""
    early: Mapped[bool] = mapped_column(Boolean, default=False)
    """A manager closed AI access early (EVT-03)."""
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    """When the job applied the cut-off (about the grace period after ``window_closes_at``)."""
    tokens_revoked: Mapped[int] = mapped_column(Integer, default=0)
    """Builder tokens revoked for this close."""


class ClosedBuilderToken(Base):
    __tablename__ = "closed_builder_tokens"
    __table_args__ = (Index("ix_closed_builder_tokens_closure_id", "closure_id"),)

    token_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("builder_tokens.id", ondelete="CASCADE"), primary_key=True
    )
    closure_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("access_closures.id", ondelete="CASCADE")
    )
