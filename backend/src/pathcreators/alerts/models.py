"""Alert tables (E12.S3, OPS-04, NFR-04).

* ``alert_states``: one row per alert, keyed by event, kind and subject (a team, an upstream,
  a builder token, or the gateway). Platform alerts (an upstream near its limit or unhealthy)
  have no event: they go once to the platform's managers. ``firing`` says whether the
  condition holds now. An alert is *sent* when it goes from not firing to firing (a threshold
  crossing), and *re-armed* when the condition stops holding: the next crossing is a new
  alert. A crossing held back by the rate limit is sent later, once the limit allows, while it
  still fires. ``details`` holds ids and numbers only, never names or addresses.
* ``alert_sends``: one row per alert sent (the hourly limit counts these), and
  ``alert_deliveries``: one row per recipient (a manager, or the chat webhook) that got it, so
  a retry reaches only those who didn't.
* ``alert_channels``: per event, the optional chat webhook (Slack-compatible). The URL is a
  secret (anyone holding it can post to the channel), so it lives sealed in the
  org-credential store; this row only points at it.
* ``token_network_sightings``: which networks a builder token was used from, per minute, for
  the "one token, many networks" flag. ``network_ref`` is a keyed hash (HMAC with a key
  derived from the ``builder_token_pepper``) of the client network (IPv4 /24, IPv6 /64),
  never the address; ``family`` (4 or 6) lets a dual-stack computer count as one network.
  Rows go with their token and are deleted after 24 hours
  (``PATHCREATORS_ALERTS_SIGHTING_RETENTION_HOURS``) by the ``alerts.token_networks``
  retention policy (``personal_data.py``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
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

import pathcreators.domain.teams.models  # teams and events tables
import pathcreators.security.credentials.models  # org_credentials
import pathcreators.security.device.models  # noqa: F401 - builder_tokens
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey

SUBJECT_MAX_LENGTH = 80
NETWORK_REF_LENGTH = 32


class AlertKind(StrEnum):
    """What went wrong. The subject says what about."""

    PROVISIONING_FAILED = "provisioning_failed"
    """A team's environment (or a part of it) gave up after its retries. Subject: team."""
    REPO_FAILED = "repo_failed"
    """A team's repository has a problem (membership sync failed, left under another name)."""
    QUOTA_80 = "quota_80"
    """A team used 80 % of a quota or spend cap. Subject: ``<team>:<service>``."""
    QUOTA_100 = "quota_100"
    """A team used all of a quota or spend cap: AI is paused for it."""
    UPSTREAM_NEAR_LIMIT = "upstream_near_limit"
    """An upstream used 80 % of its per-minute limits. Subject: upstream name."""
    UPSTREAM_UNHEALTHY = "upstream_unhealthy"
    """An upstream failed several times in a row (circuit breaker). Subject: upstream name, or
    ``AI_OUTAGE_SUBJECT`` when every upstream has (a total AI outage)."""
    GATEWAY_ERRORS = "gateway_errors"
    """Many of an event's AI requests failed in a short window. Subject: ``gateway``."""
    TOKEN_MANY_NETWORKS = "token_many_networks"  # noqa: S105 - an alert kind
    """One builder token used from several networks in a short window. Subject: token id."""
    TOKEN_BURST = "token_burst"  # noqa: S105 - an alert kind
    """One builder token sent a burst of requests. Subject: token id."""
    DATABASE_NEAR_LIMIT = "database_near_limit"
    """A team's database passed 90 % of its size limit (R-04). Subject: ``<team>:database``."""
    TEAMS_DISK_HIGH = "teams_disk_high"
    """The shared teams database server's disk is filling up (R-04). Subject: ``teams-db``."""


AI_OUTAGE_SUBJECT = "*"
"""The subject of the total-outage alert: ``upstream_unhealthy`` for every upstream at once
(``rules.outage_condition``). No upstream can be called ``*`` (``domain/upstreams/spec.py``
names are lower-case ids)."""
TOKEN_KINDS = frozenset({AlertKind.TOKEN_MANY_NETWORKS, AlertKind.TOKEN_BURST})
_KINDS_SQL = ", ".join(f"'{k.value}'" for k in AlertKind)


class SuppressedReason(StrEnum):
    COOLDOWN = "cooldown"
    """The same alert was sent less than the cooldown ago."""
    EVENT_LIMIT = "event_limit"
    """The event already had its hourly share of alerts."""
    SUPERSEDED = "superseded"
    """A more urgent alert about the same thing was sent at the same time (100 % over 80 %)."""


class AlertState(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "alert_states"
    __table_args__ = (
        UniqueConstraint("event_id", "kind", "subject", name="uq_alert_states_key"),
        Index(
            "uq_alert_states_platform_key",
            "kind",
            "subject",
            unique=True,
            postgresql_where=text("event_id IS NULL"),
        ),
        CheckConstraint(f"kind IN ({_KINDS_SQL})", name="known_kind"),
        CheckConstraint(
            "suppressed_reason IS NULL OR suppressed_reason IN "
            "('cooldown', 'event_limit', 'superseded')",
            name="known_suppressed_reason",
        ),
        Index("ix_alert_states_event_fired", "event_id", "fired_at"),
    )

    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    """Null for a platform alert (upstreams), sent to the platform's managers."""
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    subject: Mapped[str] = mapped_column(String(SUBJECT_MAX_LENGTH))
    firing: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    fired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """When it last crossed into firing."""
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When it last recovered (re-armed). Null while firing for the first time."""
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """When it was last sent (email and chat). Drives the cooldown and the hourly limit."""
    fire_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    suppressed_reason: Mapped[str | None] = mapped_column(String(16))
    """Why the last crossing was not sent (``SuppressedReason``), or null if it was."""
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    """Ids and numbers describing the last crossing (percent used, counts...)."""


class AlertSend(UUIDPrimaryKey, Base):
    """One alert sent (the outbox's ``alert.fired`` carries its id)."""

    __tablename__ = "alert_sends"
    __table_args__ = (Index("ix_alert_sends_event_sent", "event_id", "sent_at"),)

    alert_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("alert_states.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    late: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    """Held back by the rate limit at the crossing, sent once the limit allowed."""


class AlertDelivery(UUIDPrimaryKey, Base):
    """One recipient that got one send: ``email`` + the manager's user id, or ``chat``."""

    __tablename__ = "alert_deliveries"
    __table_args__ = (
        UniqueConstraint("send_id", "channel", "recipient", name="uq_alert_deliveries_once"),
        CheckConstraint("channel IN ('email', 'chat')", name="known_channel"),
    )

    send_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alert_sends.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(8))
    recipient: Mapped[str] = mapped_column(String(64))
    """The manager's user id for email, ``webhook`` for chat. Never an address."""
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AlertChannel(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "alert_channels"

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), unique=True
    )
    webhook_credential_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("org_credentials.id", ondelete="SET NULL")
    )
    """The sealed webhook URL in the org-credential store; null = no chat webhook."""
    webhook_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    webhook_set_by_user_id: Mapped[uuid.UUID | None] = mapped_column()
    """Who set it. No foreign key, like the audit log."""


class TokenNetworkSighting(Base):
    __tablename__ = "token_network_sightings"
    __table_args__ = (
        UniqueConstraint("token_id", "network_ref", "minute", name="uq_token_network_sightings"),
        CheckConstraint("requests > 0", name="requests_positive"),
        CheckConstraint("family IN (4, 6)", name="known_family"),
        CheckConstraint(
            f"char_length(network_ref) = {NETWORK_REF_LENGTH}", name="network_ref_length"
        ),
        Index("ix_token_network_sightings_event_minute", "event_id", "minute"),
        Index("ix_token_network_sightings_minute", "minute"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    token_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("builder_tokens.id", ondelete="CASCADE"))
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    network_ref: Mapped[str] = mapped_column(String(NETWORK_REF_LENGTH))
    """Keyed hash of the client network (``sightings.network_ref``); never the address."""
    family: Mapped[int] = mapped_column(SmallInteger)
    """4 or 6: an IPv4 and an IPv6 network seen in the same minute may be one computer."""
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    """The minute the requests arrived in (truncated)."""
    requests: Mapped[int] = mapped_column(Integer)
