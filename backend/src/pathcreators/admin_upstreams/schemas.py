"""Bodies of ``/api/admin/ai-gateway``."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.domain.audit.schemas import AuditEntryOut


class PriceIn(BaseModel):
    """A new price row. US dollars per million tokens. Missing fields are reported by the
    price checks (with plain words and the field), not by a generic 422."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(default="", description="Anthropic model id or pattern, * = fallback")
    upstream: str = Field(default="*", description="Upstream name or pattern, * = any")
    # Text is accepted too, so a typo gets the price checks' plain words, not a generic 422.
    input_usd_per_mtok: Decimal | str | None = None
    output_usd_per_mtok: Decimal | str | None = None
    cache_write_usd_per_mtok: Decimal | str | None = Field(
        default=None, description="Default: 1.25 x input"
    )
    cache_read_usd_per_mtok: Decimal | str | None = Field(
        default=None, description="Default: 0.1 x input"
    )
    effective_from: datetime | str | None = Field(default=None, description="Default: now")
    note: str | None = None


class PriceOut(BaseModel):
    id: uuid.UUID
    model: str
    upstream: str
    effective_from: datetime
    input_usd_per_mtok: Decimal
    output_usd_per_mtok: Decimal
    cache_write_usd_per_mtok: Decimal
    cache_read_usd_per_mtok: Decimal
    note: str | None
    status: Literal["in_effect", "scheduled", "replaced", "withdrawn"]
    """``in_effect``: the price charged now for this model and upstream; ``scheduled``: starts
    later (can still be withdrawn); ``replaced``: a newer price took over (kept as history);
    ``withdrawn``: withdrawn before it started (kept, never charged)."""
    withdrawal_closes_at: datetime | None
    """Until when a scheduled price can still be withdrawn (null otherwise)."""
    created_at: datetime


class UpstreamLimitsOut(BaseModel):
    name: str
    type: str
    enabled: bool
    tier: int
    requests_per_minute: int | None
    tokens_per_minute: int | None
    concurrency: int | None
    weight: int | None
    health: str | None
    """closed (healthy), open (cooling down) or half-open; null without data."""


class CapacityFiguresOut(BaseModel):
    ai_tokens_per_hour: int | None
    ai_requests_per_hour: int | None
    ai_concurrent_builders: int | None
    design_requests_per_hour: int | None
    source: str


class PoolCapacityOut(BaseModel):
    upstreams: list[UpstreamLimitsOut]
    pool: CapacityFiguresOut
    """What event estimates use: the enabled upstreams' limits added up (per hour), each
    measure no upstream declares taken from configuration."""
    configured: CapacityFiguresOut
    """The configured figures (``PATHCREATORS_CAPACITY_*``), the fallback."""
    from_upstreams: list[str]
    """Measures that come from upstream limits (the rest are configured)."""
    peak_factor: float


class ChangesOut(BaseModel):
    entries: list[AuditEntryOut]
