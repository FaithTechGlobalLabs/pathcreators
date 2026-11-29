"""Model allow-list and mapping (GW-11), behind a policy source per event (GW-13).

Until E06.S7 adds routing policies as data, every event gets the policy from settings:
``gateway_allowed_models`` (comma-separated patterns, default ``claude-*``) and an optional
``gateway_default_model``. A request for a model that isn't allowed is mapped to the default
when there is one, and refused (429, ``model_not_allowed``) when there isn't.
"""

from __future__ import annotations

import fnmatch
import uuid
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ModelDecision:
    model: str | None
    """The model to request upstream, or ``None``: refuse."""
    mapped_from: str | None = None
    """The requested model, when it was replaced by the default."""


@dataclass(frozen=True)
class RoutingPolicy:
    allowed_models: tuple[str, ...] = ("claude-*",)
    default_model: str | None = None
    cooldown_seconds: float = 30.0

    def allows(self, model: str) -> bool:
        return any(fnmatch.fnmatchcase(model, pattern) for pattern in self.allowed_models)

    def resolve_model(self, requested: str) -> ModelDecision:
        if requested and self.allows(requested):
            return ModelDecision(requested)
        if self.default_model:
            return ModelDecision(self.default_model, mapped_from=requested or None)
        return ModelDecision(None)


class PolicySource(Protocol):
    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy: ...


class StaticPolicySource:
    def __init__(self, policy: RoutingPolicy) -> None:
        self.policy = policy

    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy:
        return self.policy
