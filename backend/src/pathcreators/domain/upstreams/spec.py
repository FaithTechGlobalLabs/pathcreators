"""What an upstream is, as plain data the gateway can route on (GW-12, ADR-008, ADR-010).

There are exactly three upstream types. Claude subscription seats are **not** one of them:
they were removed by the owner (ADR-010), so ``subscription`` is refused here, by the
database check constraint and by the adapter registry, and no screen offers it.
"""

from __future__ import annotations

import fnmatch
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class UpstreamType(StrEnum):
    ANTHROPIC_API = "anthropic_api"
    """A key of the Anthropic API key pool (tier 1, ADR-001)."""
    CLOUD_CLAUDE = "cloud_claude"
    """Claude through a cloud provider (Bedrock, Vertex): failover tier. Adapter: E06.S7."""
    OTHER_PROVIDER = "other_provider"
    """Another LLM provider through translation, gated by GW-15. Adapter: E06.S7."""


UPSTREAM_TYPES: tuple[str, ...] = tuple(t.value for t in UpstreamType)

_REMOVED = {"subscription", "claude_subscription", "subscription_seat", "seat"}
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


class UnsupportedUpstreamTypeError(ValueError):
    """Not one of the three upstream types."""


def parse_upstream_type(value: str) -> UpstreamType:
    normalised = value.strip().lower()
    if normalised in _REMOVED:
        raise UnsupportedUpstreamTypeError(
            f"upstream type {value!r} is not supported: Claude subscription seats were removed "
            f"(ADR-010). Use one of: {', '.join(UPSTREAM_TYPES)}"
        )
    try:
        return UpstreamType(normalised)
    except ValueError:
        raise UnsupportedUpstreamTypeError(
            f"unknown upstream type {value!r}; use one of: {', '.join(UPSTREAM_TYPES)}"
        ) from None


@dataclass(frozen=True)
class Capabilities:
    """What an upstream can do, so the pool never sends it a request it can't serve (GW-15)."""

    tool_use: bool = True
    streaming: bool = True
    context_tokens: int = 200_000
    max_output_tokens: int | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> Capabilities:
        raw = dict(raw or {})
        unknown = set(raw) - {"tool_use", "streaming", "context_tokens", "max_output_tokens"}
        if unknown:
            raise ValueError(f"unknown capability keys: {sorted(unknown)}")
        return cls(**raw)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_use": self.tool_use,
            "streaming": self.streaming,
            "context_tokens": self.context_tokens,
            "max_output_tokens": self.max_output_tokens,
        }


@dataclass(frozen=True)
class UpstreamSpec:
    """One upstream: type, endpoint, credential reference, models, tier, status.

    ``credential_id`` points at an ``org_credentials`` row; the value itself is opened only
    by the gateway, in memory. ``models`` lists the model patterns this upstream offers
    (empty = any); ``model_map`` maps a requested model to the id this upstream serves
    (``"*"`` = default for anything not listed).
    """

    name: str
    type: UpstreamType
    base_url: str
    credential_id: uuid.UUID | None = None
    enabled: bool = True
    tier: int = 1
    models: tuple[str, ...] = ()
    model_map: Mapping[str, str] = field(default_factory=dict)
    capabilities: Capabilities = field(default_factory=Capabilities)
    limits: Mapping[str, int] = field(default_factory=dict)
    """Capacity hints (``requests_per_minute``, ``tokens_per_minute``, ``concurrency``) for
    load spreading and the capacity-used metric (E06.S3/E06.S7)."""
    settings: Mapping[str, str] = field(default_factory=dict)
    """Adapter-specific, non-secret settings (a cloud region or project)."""

    def __post_init__(self) -> None:
        if not NAME_PATTERN.match(self.name):
            raise ValueError(f"upstream name {self.name!r} must be a short lower-case id")
        if not isinstance(self.type, UpstreamType):
            object.__setattr__(self, "type", parse_upstream_type(str(self.type)))
        if not self.base_url.startswith(("https://", "http://")):
            raise ValueError(f"upstream {self.name}: base_url must be an http(s) URL")
        if self.tier < 1:
            raise ValueError(f"upstream {self.name}: tier must be 1 or more")

    def offers(self, model: str) -> bool:
        return not self.models or any(fnmatch.fnmatchcase(model, p) for p in self.models)

    def served_model(self, requested: str) -> str:
        return self.model_map.get(requested) or self.model_map.get("*") or requested
