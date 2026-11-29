"""The ``spend_prices`` table: the cost model's prices, as data (COST-01, NFR-07), and
``spend_event_prices``: the prices an open event is frozen at.

Only values someone changed are stored; every other key uses its estimated default from
``model.CATALOGUE``. ``confirmed`` says the value is a real price (a quote or an invoice), not
an estimate. Changes are audited (``spend.price_set``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.events.models  # noqa: F401  (the events table)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

KEY_MAX_LENGTH = 64
NOTE_MAX_LENGTH = 200


class SpendPrice(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "spend_prices"
    __table_args__ = (
        CheckConstraint("value >= 0", name="value_not_negative"),
        CheckConstraint(f"length(key) BETWEEN 1 AND {KEY_MAX_LENGTH}", name="key_length"),
    )

    key: Mapped[str] = mapped_column(String(KEY_MAX_LENGTH), unique=True)
    """One of ``model.CATALOGUE``'s keys."""
    value: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """A real price, not an estimate."""
    note: Mapped[str | None] = mapped_column(String(NOTE_MAX_LENGTH))
    """Why it changed. Who changed it is in the audit log only."""


class SpendEventPrices(Base):
    """The prices an event's teams are costed at once its AI access has opened: budgets are
    frozen against later price changes (coordinator decision, E13.S3 review). Written by a price
    change for every event already open, with the prices in force before it; an event without
    a row uses today's prices (none changed since it opened)."""

    __tablename__ = "spend_event_prices"

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    prices: Mapped[dict[str, str]] = mapped_column(JSONB)
    """``{key: value}`` as decimal strings, every key of the catalogue."""
    frozen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
