"""Bodies of the upstream and routing admin API. Credentials are referenced by name; no body
ever carries a secret (they live in the write-only credential store)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class UpstreamIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Short id, e.g. anthropic-key-1")
    type: str = Field(description="anthropic_api, cloud_claude or other_provider")
    base_url: str
    credential: str | None = Field(
        default=None, description="Name of a stored org credential (never the value)"
    )
    tier: int = 1
    enabled: bool = True
    models: list[str] = Field(default_factory=list, description="Model patterns offered")
    model_map: dict[str, str] = Field(
        default_factory=dict, description="Requested model → model id this upstream serves"
    )
    capabilities: dict[str, Any] = Field(default_factory=dict)
    limits: dict[str, int] = Field(
        default_factory=dict, description="requests_per_minute, tokens_per_minute, weight…"
    )
    settings: dict[str, str] = Field(
        default_factory=dict, description="provider, region, project… (never secrets)"
    )


class UpstreamPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str | None = None
    credential: str | None = None
    tier: int | None = None
    enabled: bool | None = None
    models: list[str] | None = None
    model_map: dict[str, str] | None = None
    capabilities: dict[str, Any] | None = None
    limits: dict[str, int] | None = None
    settings: dict[str, str] | None = None


class HealthOut(BaseModel):
    state: str
    """closed (healthy), open (cooling down after failures) or half-open (being re-tried)."""
    failures: int
    last_error: str
    served: int


class CapabilityOut(BaseModel):
    passed: bool
    current: bool
    """Made with the upstream's current configuration (a change voids the result)."""
    counts: bool
    """It clears the upstream for events (passed, current, and real unless mock is accepted)."""
    task: str
    ran_at: datetime
    served_model: str
    claude_code_version: str
    results: dict[str, Any]


class UpstreamOut(BaseModel):
    id: uuid.UUID
    name: str
    type: str
    provider: str
    base_url: str
    credential: str | None
    enabled: bool
    tier: int
    models: list[str]
    model_map: dict[str, str]
    capabilities: dict[str, Any]
    level: str
    """Capability tag: claude_code, chat or unsuitable (GW-15)."""
    limits: dict[str, int]
    settings: dict[str, str]
    health: HealthOut | None
    capability: CapabilityOut | None


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tiers: list[list[str]] = Field(
        default_factory=list,
        description="Upstream names per tier: primary first, then the fallback order",
    )
    allowed_models: list[str] = Field(default_factory=lambda: ["claude-*"])
    default_model: str | None = None
    allowed_types: list[str] = Field(default_factory=lambda: ["anthropic_api", "cloud_claude"])


class EffectiveUpstreamOut(BaseModel):
    upstream: str
    type: str
    tier: int | None
    """Position in this event's failover order (1 = primary), when it serves."""
    serves: bool
    reason: str
    """Why it doesn't serve this event (empty when it does)."""


class PolicyOut(BaseModel):
    event_id: uuid.UUID
    custom: bool
    """False: the event uses the default policy."""
    tiers: list[list[str]]
    allowed_models: list[str]
    default_model: str | None
    allowed_types: list[str]
    effective: list[EffectiveUpstreamOut]


class CapabilityRunOut(BaseModel):
    ran_at: datetime
    passed: bool
    current: bool
    task: str
    served_model: str
    claude_code_version: str
    results: dict[str, Any]
