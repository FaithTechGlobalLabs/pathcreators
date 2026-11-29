"""The outbox tables: domain events waiting to be handled, and who has handled them.

* ``outbox_events``: one row per domain event (``team.approved``...), added in the **same
  transaction** as the change it describes, so a change never commits without its event and
  an event never exists for a change that rolled back. ``attempts`` is counted when a
  dispatcher *claims* the event (``claimed_until`` is its lease), so a crash or a poison
  event still counts towards ``failed_at``.
* ``outbox_deliveries``: one row per (event, subscriber) that handled it successfully. A
  subscriber's own writes and its delivery row commit together, so a subscriber that only
  touches the database runs exactly once; one that calls the outside world runs at least once
  and must be idempotent (``README.md``).

Rows are kept after dispatch: they are the job log the demo looks at. A retention job can
delete dispatched rows later (E05.S3's periodic jobs); deliveries cascade.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, UUIDPrimaryKey

TYPE_MAX_LENGTH = 64
AGGREGATE_TYPE_MAX_LENGTH = 32
SUBSCRIBER_MAX_LENGTH = 64
ERROR_MAX_LENGTH = 500


class OutboxEvent(UUIDPrimaryKey, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        CheckConstraint("dispatched_at IS NULL OR failed_at IS NULL", name="dispatched_or_failed"),
        # The dispatcher's query: undispatched, not given up on, due, oldest first.
        Index(
            "ix_outbox_events_due",
            "next_attempt_at",
            "seq",
            postgresql_where=text("dispatched_at IS NULL AND failed_at IS NULL"),
        ),
        Index("ix_outbox_events_type_seq", "type", "seq"),
        Index("ix_outbox_events_team_id", "team_id"),
        # "Does this aggregate have an earlier event still waiting?" (per-aggregate order).
        Index(
            "ix_outbox_events_aggregate_pending",
            "aggregate_id",
            "seq",
            postgresql_where=text("dispatched_at IS NULL AND failed_at IS NULL"),
        ),
        CheckConstraint(
            "(aggregate_type IS NULL) = (aggregate_id IS NULL)", name="aggregate_complete"
        ),
    )

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    """Insertion order: events are dispatched oldest first."""
    type: Mapped[str] = mapped_column(String(TYPE_MAX_LENGTH))
    """Dotted, past tense: ``team.approved``."""
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    """IDs and values a subscriber needs. Never secrets, never people's addresses."""
    aggregate_type: Mapped[str | None] = mapped_column(String(AGGREGATE_TYPE_MAX_LENGTH))
    """What the event is about, e.g. ``team``. With ``aggregate_id`` it orders delivery."""
    aggregate_id: Mapped[uuid.UUID | None] = mapped_column()
    """Events with the same aggregate are delivered one after the other, in ``seq`` order: a
    later one waits while an earlier one is still pending or retrying (``README.md``)."""
    event_id: Mapped[uuid.UUID | None] = mapped_column()
    """The hackathon event it belongs to, if any. No foreign key: rows outlive what they name."""
    team_id: Mapped[uuid.UUID | None] = mapped_column()
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    """When the change happened (the transaction's time)."""
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    """Not dispatched before this time (backoff after a failed subscriber)."""
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Lease: a dispatcher is running this event's subscribers until then. Nobody else claims
    it meanwhile; if the dispatcher dies, the lease runs out and the event is claimed again
    (its attempt already counted)."""
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Every subscriber has handled it."""
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Gave up after the last attempt. Needs a person: ``python -m pathcreators.outbox retry``."""
    last_error: Mapped[str | None] = mapped_column(String(ERROR_MAX_LENGTH))
    """``subscriber: ErrorType: message`` of the last failure, cut short."""


class OutboxDelivery(UUIDPrimaryKey, Base):
    __tablename__ = "outbox_deliveries"
    __table_args__ = (
        UniqueConstraint(
            "outbox_event_id", "subscriber", name="uq_outbox_deliveries_event_subscriber"
        ),
    )

    outbox_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("outbox_events.id", ondelete="CASCADE")
    )
    subscriber: Mapped[str] = mapped_column(String(SUBSCRIBER_MAX_LENGTH))
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
