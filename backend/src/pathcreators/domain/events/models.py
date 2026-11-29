"""The Event entity (requirements §9, EVT-01).

All times are stored in UTC; ``timezone`` is the IANA zone the event happens in, used to
enter and show its times. The API checks the rules between the times and answers in plain
words (``validation.py``); the check constraints here repeat the ordering rules so that no
code path (or concurrent edit) can store an event that breaks them.

``miro_mode`` (E08.S1) picks the Miro board model for the event's teams.

``slug`` (E07.S4) names the event in team app hostnames (``<team>.<slug>.apps.<zone>``). It is
unique: a database trigger (migration ``099e187d890c``) makes it from the name (or the base the
service passes) and adds ``-2``, ``-3``… on a collision, under an advisory lock so concurrent
inserts can't both take one. It follows renames only until a team environment exists, and the
trigger refuses any change once AI access has opened.

``skill_version``, ``close_policy`` and a stored ``status`` arrive with the stories that use
them (E09, E13). The status is worked out from the times (``service.py``); closing AI access
early or extending it (EVT-03, E06.S4, ``window.py``) moves ``window_closes_at`` and records
``window_closed_early_at``.

Deleting an event deletes its per-event manager grants (``role_grants`` FK, ON DELETE
CASCADE). A database trigger writes a ``role.revoked`` audit entry for each of those grants
first (migration ``14fda444b7f8``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    FetchedValue,
    ForeignKey,
    Integer,
    String,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

NAME_MAX_LENGTH = 120
TIMEZONE_MAX_LENGTH = 64
SLUG_MAX_LENGTH = 40
SLUG_BASE_LENGTH = 30


class Event(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        CheckConstraint(
            "build_starts_at >= starts_at AND build_starts_at < ends_at",
            name="build_starts_during_event",
        ),
        CheckConstraint("window_opens_at <= build_starts_at", name="window_open_by_build_start"),
        # A window closed early (E06.S4, EVT-03) may end before building starts or within its
        # first hour; it still can't end before it opened.
        CheckConstraint(
            "window_closes_at > build_starts_at OR window_closed_early_at IS NOT NULL",
            name="window_open_while_building",
        ),
        CheckConstraint(
            "window_closes_at >= window_opens_at + interval '1 hour'"
            " OR window_closed_early_at IS NOT NULL",
            name="window_at_least_one_hour",
        ),
        CheckConstraint(
            "window_closed_early_at IS NULL OR (window_closes_at = window_closed_early_at"
            " AND window_closes_at >= window_opens_at)",
            name="closed_early_after_opening",
        ),
        CheckConstraint("max_teams > 0 AND max_team_size > 0", name="positive_limits"),
        CheckConstraint(
            "quota_ai_tokens >= 0 AND quota_ai_requests >= 0 AND quota_design_requests >= 0",
            name="quotas_not_negative",
        ),
        CheckConstraint("spend_cap_usd > 0", name="positive_spend_cap"),
        CheckConstraint(
            "miro_mode IN ('board_per_team', 'frame_per_team')", name="known_miro_mode"
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH))
    slug: Mapped[str] = mapped_column(
        String(SLUG_MAX_LENGTH), unique=True, server_default=FetchedValue()
    )
    """One DNS label, unique across events (see the module docstring). Read-only in the API."""
    timezone: Mapped[str] = mapped_column(String(TIMEZONE_MAX_LENGTH))
    """IANA zone the event happens in, e.g. ``Asia/Beirut``. Times are entered and shown in it."""
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    build_starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_opens_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """When the gateways start letting this event's builders in (EVT-01, GW-02)."""
    window_closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """When the gateways stop (GW-07, DES-05). Close early and extend (EVT-03, ``window.py``)
    move this time itself, so builder tokens, whose expiry is computed from it, follow."""
    window_closed_early_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When a manager closed AI access early (EVT-03); cleared again by an extension. While set,
    the window may be shorter than an hour or end before building starts."""

    max_teams: Mapped[int] = mapped_column(Integer)
    max_team_size: Mapped[int] = mapped_column(Integer)

    # Default quotas for each team in this event (requirements §9 ``default_quotas``). Each
    # team's own quota rows (E06.S3) start from these.
    quota_ai_tokens: Mapped[int] = mapped_column(BigInteger)
    """AI tokens per team for the whole event."""
    quota_ai_requests: Mapped[int] = mapped_column(Integer)
    """AI requests (model calls) per team for the whole event."""
    quota_design_requests: Mapped[int] = mapped_column(Integer)
    """Design gateway (Mobbin) calls per team for the whole event."""
    spend_cap_usd: Mapped[int] = mapped_column(Integer)
    """Hard spend cap per team, in whole US dollars (COST-01, D-06)."""

    auto_approve_teams: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """Approve teams as they register, up to ``max_teams`` (D-11). Off: an event manager
    approves each one. Managers can reject a team either way."""

    miro_mode: Mapped[str] = mapped_column(
        String(16), default="board_per_team", server_default="board_per_team"
    )
    """How teams brainstorm in Miro (D-03, ADR-007, E08.S1): ``board_per_team`` (each team gets
    its own board from the template, the default) or ``frame_per_team`` (one shared board with a
    frame per team: the fallback if anonymous editing needs a plan we don't have). It applies
    to boards made after the change; existing boards stay as they are."""

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
