"""What an upstream is, as plain data the gateway can route on (GW-12, ADR-008, ADR-010).

There are exactly three upstream types. Claude subscription seats are **not** one of them:
they were removed by the owner (ADR-010), so ``subscription`` is refused here, by the
database check constraint and by the adapter registry, and no screen offers it.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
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

CLOUD_PROVIDERS: tuple[str, ...] = ("bedrock", "vertex")
"""``cloud_claude`` upstreams name their cloud in ``settings["provider"]``."""

AWS_REGION = re.compile(r"^[a-z]{2}(-gov)?-[a-z]+-[0-9]{1,2}$")
GCP_REGION = re.compile(r"^(global|[a-z]+-[a-z]+[0-9]{1,2})$")
GCP_PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
"""Strict shapes for the cloud settings that end up in URLs (``us-east-1``; ``us-east5`` or
``global``; a GCP project id)."""

CLAUDE_CODE_MIN_CONTEXT = 100_000
"""Context window (tokens) below which a model can't hold a Claude Code session (GW-15)."""

_REMOVED = {"subscription", "claude_subscription", "subscription_seat", "seat"}
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@\-\[\]]{0,127}$")
_MODEL_PATTERN = re.compile(r"^[A-Za-z0-9*?][A-Za-z0-9._:@*?\-\[\]]{0,127}$")


def valid_model_id(value: object) -> bool:
    """A model id the gateway will put in a URL or a price lookup: letters, digits and
    ``. _ : @ - [ ]`` only, at most 128 characters, never ``..``. No ``/``, whitespace or
    control characters, so it can't walk a cloud URL path (Vertex puts it in the path)."""
    return isinstance(value, str) and bool(_MODEL_ID.fullmatch(value)) and ".." not in value


def valid_model_pattern(value: object) -> bool:
    """A model id or ``fnmatch`` pattern (``*``, ``?``) with the same character rules."""
    return isinstance(value, str) and bool(_MODEL_PATTERN.fullmatch(value)) and ".." not in value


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

    def level(self) -> str:
        """Capability tag (GW-15): ``claude_code`` (tool use, streaming and a context window
        big enough for a Claude Code session), ``chat`` (streams, but can't drive tools) or
        ``unsuitable``."""
        if self.tool_use and self.streaming and self.context_tokens >= CLAUDE_CODE_MIN_CONTEXT:
            return "claude_code"
        if self.streaming:
            return "chat"
        return "unsuitable"

    def meets_claude_code(self) -> bool:
        return self.level() == "claude_code"

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_use": self.tool_use,
            "streaming": self.streaming,
            "context_tokens": self.context_tokens,
            "max_output_tokens": self.max_output_tokens,
        }


class UpstreamSpecError(ValueError):
    """An upstream that breaks a rule, in plain words for the admin, with the field it is
    about (#42)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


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
        if not NAME_PATTERN.fullmatch(self.name):
            raise UpstreamSpecError(
                "name",
                "Use 2 to 64 lower-case letters, digits, hyphens or underscores for the name, "
                "like anthropic-1.",
            )
        if not isinstance(self.type, UpstreamType):
            object.__setattr__(self, "type", parse_upstream_type(str(self.type)))
        if not self.base_url.startswith(("https://", "http://")):
            raise UpstreamSpecError(
                "base_url",
                "Give the provider's address starting with https://, like "
                "https://api.anthropic.com.",
            )
        if self.tier < 1:
            raise UpstreamSpecError("tier", "Use tier 1 or more: tier 1 is tried first.")
        for pattern in self.models:
            if not valid_model_pattern(pattern):
                raise UpstreamSpecError(
                    "models",
                    f"“{pattern}” isn't a model name. Use names like claude-sonnet-4-5, or a "
                    "pattern like claude-*.",
                )
        for requested, served in self.model_map.items():
            if not (requested == "*" or valid_model_pattern(requested)):
                raise UpstreamSpecError(
                    "model_map",
                    f"“{requested}” isn't a model name to map from. Use a name like "
                    "claude-sonnet-4-5, a pattern like claude-*, or * for anything else.",
                )
            if not valid_model_id(served):
                raise UpstreamSpecError(
                    "model_map",
                    f"“{served}” isn't a model id this upstream could serve. Use the provider's "
                    "own model id.",
                )

    @property
    def provider(self) -> str:
        """``bedrock`` / ``vertex`` for cloud Claude, ``openai`` for translated providers
        (the only wire format built so far), ``anthropic`` for the key pool."""
        if self.type is UpstreamType.CLOUD_CLAUDE:
            return str(self.settings.get("provider", "")).lower()
        if self.type is UpstreamType.OTHER_PROVIDER:
            return str(self.settings.get("provider", "openai")).lower()
        return "anthropic"

    def fingerprint(self) -> str:
        """What a capability test result is valid for (GW-15): type, endpoint, models, model
        mapping, capabilities and settings. Changing any of them means testing again; tier,
        status and the credential (rotations) don't."""
        material = json.dumps(
            {
                "type": self.type.value,
                "base_url": self.base_url,
                "models": list(self.models),
                "model_map": dict(sorted(self.model_map.items())),
                "capabilities": self.capabilities.to_dict(),
                "settings": dict(sorted(self.settings.items())),
            },
            sort_keys=True,
        )
        return hashlib.sha256(material.encode()).hexdigest()[:32]

    def offers(self, model: str) -> bool:
        return not self.models or any(fnmatch.fnmatchcase(model, p) for p in self.models)

    def served_model(self, requested: str) -> str:
        return self.model_map.get(requested) or self.model_map.get("*") or requested
