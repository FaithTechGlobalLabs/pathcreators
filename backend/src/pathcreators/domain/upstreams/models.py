"""The ``upstreams`` table: upstreams are data, changed without a deploy (GW-12).

The type column has a check constraint listing the three types, so even raw SQL can't add a
``subscription`` upstream (ADR-010). Credentials are referenced by id, never stored here.
Routing policies per event and the admin API arrive with E06.S7; price tables with E06.S3.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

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
