"""The ``upstreams`` table: upstreams are data, changed without a deploy (GW-12).

The type column has a check constraint listing the three types, so even raw SQL can't add a
``subscription`` upstream (ADR-010). Credentials are referenced by id, never stored here.

``routing_policies`` holds one routing policy per event (GW-13): tiers (primary first, then the
fallback order), allowed models, default model and allowed upstream types. Its type list has a
check constraint too. ``upstream_capability_tests`` stores every GW-15 capability test run, so
an other provider can be enabled for an event only once a passing result exists for its
current configuration (``fingerprint``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

import pathcreators.domain.events.models  # noqa: F401  (the events table)
from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey
from pathcreators.domain.upstreams.spec import UPSTREAM_TYPES, Capabilities, UpstreamSpec

_TYPES_SQL = ", ".join(f"'{t}'" for t in UPSTREAM_TYPES)


class Upstream(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "upstreams"
    __table_args__ = (
        CheckConstraint(f"type IN ({_TYPES_SQL})", name="type"),
        CheckConstraint("name ~ '^[a-z0-9][a-z0-9_-]{1,63}$'", name="name_format"),
        CheckConstraint("tier >= 1", name="tier_positive"),
        CheckConstraint("base_url ~ '^https?://'", name="base_url_http"),
    )

    name: Mapped[str] = mapped_column(String(64), unique=True)
    type: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(String(500))
    credential_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("org_credentials.id", ondelete="RESTRICT")
    )
    """The credential this upstream authenticates with. A credential in use can't be deleted."""
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    tier: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    models: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    model_map: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    limits: Mapped[dict[str, int]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    settings: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))

    def spec(self) -> UpstreamSpec:
        return UpstreamSpec(
            name=self.name,
            type=self.type,  # type: ignore[arg-type]  # parsed (and refused) in __post_init__
            base_url=self.base_url,
            credential_id=self.credential_id,
            enabled=self.enabled,
            tier=self.tier,
            models=tuple(self.models or ()),
            model_map=dict(self.model_map or {}),
            capabilities=Capabilities.from_dict(self.capabilities),
            limits=dict(self.limits or {}),
            settings=dict(self.settings or {}),
        )


_TYPES_JSON = "[" + ", ".join(f'"{t}"' for t in UPSTREAM_TYPES) + "]"


class RoutingPolicyRow(UUIDPrimaryKey, Timestamps, Base):
    """One event's routing policy (GW-13). No row: the default policy applies."""

    __tablename__ = "routing_policies"
    __table_args__ = (
        CheckConstraint(f"allowed_types <@ '{_TYPES_JSON}'::jsonb", name="allowed_types_known"),
        CheckConstraint("jsonb_typeof(tiers) = 'array'", name="tiers_array"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), unique=True
    )
    tiers: Mapped[list[list[str]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    """Upstream names per tier, primary first (``[["key-1", "key-2"], ["bedrock-1"]]``)."""
    allowed_models: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[\"claude-*\"]'::jsonb")
    )
    default_model: Mapped[str | None] = mapped_column(String(100))
    allowed_types: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text('\'["anthropic_api", "cloud_claude"]\'::jsonb')
    )


class CapabilityTestRow(UUIDPrimaryKey, Timestamps, Base):
    """One run of the GW-15 capability test: a scripted Claude Code build task through one
    upstream. Metadata and counts only, never prompts or answers."""

    __tablename__ = "upstream_capability_tests"
    __table_args__ = (Index("ix_upstream_capability_tests_upstream_ran", "upstream_id", "ran_at"),)

    upstream_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("upstreams.id", ondelete="CASCADE"))
    upstream_name: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    """``UpstreamSpec.fingerprint()`` when the test ran: a later config change voids it."""
    served_model: Mapped[str] = mapped_column(String(100))
    passed: Mapped[bool] = mapped_column(Boolean)
    task: Mapped[str] = mapped_column(String(16))
    """``real`` (the natural-language build task, go-live) or ``mock`` (a scripted mock
    upstream: proves the wiring only; counted outside staging and production)."""
    claude_code_version: Mapped[str] = mapped_column(String(64))
    results: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """Tool calls per tool, streamed events, turns, failures, duration."""
    ran_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
