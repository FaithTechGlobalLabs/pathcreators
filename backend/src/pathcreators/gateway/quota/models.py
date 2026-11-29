"""The ``team_quotas`` table: each team's gateway quota (requirements §9 *Quota*: team, service,
unit, limit, used, rate limit; GW-02, GW-06, PROV-01c, D-06).

One row per team and service. The AI row is created from the event's defaults when the team
is approved (``provision.py``, through the outbox); a person can change it later
(``python -m pathcreators.gateway.quota set``), and then ``source`` says ``manual``.

* ``budget_micros`` is the AI quota **in cost** (D-06), in micro-dollars (``unit``
  ``usd_micros``). The event's spend cap is enforced on top of it, live: the gateway uses the
  lower of the two, so lowering an event's cap mid-event takes effect at once.
* ``token_limit`` / ``request_limit`` come from the event's ``default_quotas`` (EVT-01). 0
  means the event gives teams no AI. Tokens counted are input, output and cache writes;
  cache reads count only in the cost budget (``service.quota_tokens``).
* ``rate_per_minute`` / ``burst`` are the team's token bucket (requests); ``max_concurrent``
  caps requests in flight, which also bounds how far concurrent requests can overshoot.
* ``used_*`` are totals the gateway's metering writer adds to in batches (seconds behind the
  live counters in Redis), so the team page and the console read one row, never a sum.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.teams.models  # noqa: F401  (teams and events tables)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

AI = "ai"
DESIGN = "design"
USD_MICROS = "usd_micros"


class TeamQuota(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "team_quotas"
    __table_args__ = (
        UniqueConstraint("team_id", "service"),
        CheckConstraint("service IN ('ai', 'design')", name="known_service"),
        CheckConstraint("unit IN ('usd_micros', 'requests')", name="known_unit"),
        CheckConstraint("source IN ('event_defaults', 'manual')", name="known_source"),
        CheckConstraint(
            "budget_micros >= 0 AND token_limit >= 0 AND request_limit >= 0",
            name="limits_not_negative",
        ),
        CheckConstraint(
            "rate_per_minute > 0 AND burst > 0 AND max_concurrent > 0", name="positive_rates"
        ),
        CheckConstraint(
            "used_micros >= 0 AND used_tokens >= 0 AND used_requests >= 0",
            name="used_not_negative",
        ),
    )

    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    service: Mapped[str] = mapped_column(String(16), default=AI)
    unit: Mapped[str] = mapped_column(String(16), default=USD_MICROS)
    budget_micros: Mapped[int] = mapped_column(BigInteger)
    token_limit: Mapped[int] = mapped_column(BigInteger)
    request_limit: Mapped[int] = mapped_column(BigInteger)
    rate_per_minute: Mapped[int] = mapped_column(Integer)
    burst: Mapped[int] = mapped_column(Integer)
    max_concurrent: Mapped[int] = mapped_column(Integer)
    used_micros: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    used_tokens: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    used_requests: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(16), default="event_defaults")
