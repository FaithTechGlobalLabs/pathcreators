"""The ``ai_usage_records`` table: one row per AI gateway request that passed the builder-token
check (GW-05, GW-10, GW-13 "usage records show which upstream served each request").

Metadata only: who (builder, team, event, token ids), when, route, models, upstream, status,
outcome, sizes, token counts, cost and the price it was charged at. **No column can hold
prompt or response content**, and nothing parsed from a body other than the model name and
the token counts is ever written (``tests/gateway/test_no_content_logging.py``,
``tests/unit/test_metering.py::test_usage_rows_have_no_content_columns``).

Written in batches by the gateway (``writer.py``). Rows go with their team or event (``ON
DELETE CASCADE``); a deleted builder's rows stay, without the id (``ON DELETE SET NULL``).
30 days after the event ends the ``usage.records`` retention policy clears the builder and
token ids too, keeping per-team and per-event usage (``retention.py``, ``personal_data.py``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams and events tables)
from pathcreators.db.base import Base, UUIDPrimaryKey

MODEL_MAX_LENGTH = 100


class AIUsageRecord(Base):
    __tablename__ = "ai_usage_records"
    __table_args__ = (
        Index("ix_ai_usage_records_team_occurred", "team_id", "occurred_at"),
        Index("ix_ai_usage_records_event_occurred", "event_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    record_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    """Made by the gateway when the request arrived: the idempotency key of the write."""
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """When the request arrived."""
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    builder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    token_id: Mapped[uuid.UUID | None] = mapped_column()
    route: Mapped[str] = mapped_column(String(40))
    requested_model: Mapped[str] = mapped_column(String(MODEL_MAX_LENGTH))
    served_model: Mapped[str] = mapped_column(String(MODEL_MAX_LENGTH))
    upstream: Mapped[str] = mapped_column(String(64))
    status: Mapped[int] = mapped_column(SmallInteger)
    outcome: Mapped[str] = mapped_column(String(48))
    stream: Mapped[bool] = mapped_column(Boolean)
    complete: Mapped[bool] = mapped_column(Boolean)
    output_estimated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """The stream was cut before the final usage: output tokens are an estimate."""
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cache_creation_input_tokens: Mapped[int] = mapped_column(Integer)
    cache_read_input_tokens: Mapped[int] = mapped_column(Integer)
    cost_micros: Mapped[int] = mapped_column(BigInteger)
    """Micro-dollars (D-06)."""
    price_ref: Mapped[str] = mapped_column(String(40))
    """The ``model_prices`` row id it was priced at (``default`` for the built-in prices)."""
    request_bytes: Mapped[int] = mapped_column(Integer)
    response_bytes: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[list[str]] = mapped_column(JSONB)
    """Upstream attempts, e.g. ``["key-a:5xx", "key-b:ok"]`` (names and reasons only)."""


class AIUsageUpstreamTotal(Base):
    """What each upstream served one team, per served model: requests, tokens and cost,
    kept up to date by the metering writer in the same transaction as the rows
    (``writer.py``). The console's routing panel reads an event's totals from here, a few
    hundred rows, instead of grouping every usage record of the event on each poll (E14.S6
    R-43). Only rows that an upstream served (``upstream`` not empty) are counted, as the
    panel shows.

    Rows go with their team or event (``ON DELETE CASCADE``), as the usage records do. They
    stay when the retention policy deletes old records: per-event usage is kept."""

    __tablename__ = "ai_usage_upstream_totals"
    __table_args__ = (Index("ix_ai_usage_upstream_totals_event_id", "event_id"),)

    team_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True
    )
    upstream: Mapped[str] = mapped_column(String(64), primary_key=True)
    served_model: Mapped[str] = mapped_column(String(MODEL_MAX_LENGTH), primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    requests: Mapped[int] = mapped_column(BigInteger)
    input_tokens: Mapped[int] = mapped_column(BigInteger)
    output_tokens: Mapped[int] = mapped_column(BigInteger)
    cache_creation_input_tokens: Mapped[int] = mapped_column(BigInteger)
    cache_read_input_tokens: Mapped[int] = mapped_column(BigInteger)
    cost_micros: Mapped[int] = mapped_column(BigInteger)


class DesignUsage(UUIDPrimaryKey, Base):
    """Design gateway usage (E10.S1, DES-04): **counts only**, one row per team, builder and
    tool. No query, no result and no image is ever stored (DES-07, Mobbin terms cl. 3.2);
    there is no column that could hold one (``tests/design_gateway/test_licence.py``).

    Written in batches by the gateway (``design.py``). ``requests`` are searches Mobbin
    served (they count against the team's design quota); ``failed`` ones Mobbin didn't serve
    (given back to the quota); ``refused`` ones the gateway turned away (quota or rate
    limit). A deleted builder's counts stay with the team (``ON DELETE SET NULL``); 30 days
    after the event the ``design.usage`` retention policy clears ``builder_id`` too.
    """

    __tablename__ = "design_usage"
    __table_args__ = (
        UniqueConstraint("team_id", "builder_id", "tool"),
        Index("ix_design_usage_event_id", "event_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    builder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    tool: Mapped[str] = mapped_column(String(32))
    requests: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    failed: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    refused: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    results: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    first_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
