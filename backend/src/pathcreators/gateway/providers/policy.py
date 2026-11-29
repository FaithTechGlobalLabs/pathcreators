"""The routing policy for one event (GW-11, GW-13, GW-15, C-12, ADR-008, ADR-010).

A policy says, for the requests of one event:

* **which models** builders may ask for (``allowed_models``) and what to serve instead of a
  model that isn't allowed (``default_model``; unset: refuse with 429 ``model_not_allowed``);
* **which upstreams, in which order** (``tiers``): the first tier is the primary, the next
  ones the fallback order. Load is spread across the healthy upstreams of a tier. No tiers:
  every upstream serves at its own ``tier``;
* **which upstream types** may serve (``allowed_types``). Other providers are off unless the
  event allows ``other_provider`` **and** that upstream passed its GW-15 capability test with
  exactly its current configuration (``Clearance.fingerprint``, checked against
  ``spec.fingerprint()`` on every request) **for the model it would serve**
  (``Clearance.models``: each mapped model needs its own passing test) **and** its capability
  tag is ``claude_code``. There is no subscription type (ADR-010).

Events without a policy row get ``default_policy()``: the settings' model list, Anthropic API
keys and cloud Claude, every upstream by its own tier. Policies are data (``routing_policies``
table), read per request through a cache that a change invalidates (``routing.py``).
"""

from __future__ import annotations

import fnmatch
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from typing import Protocol

from pathcreators.domain.upstreams.spec import UpstreamSpec, UpstreamType, valid_model_id

DEFAULT_ALLOWED_TYPES: frozenset[UpstreamType] = frozenset(
    {UpstreamType.ANTHROPIC_API, UpstreamType.CLOUD_CLAUDE}
)
"""D-01: the Anthropic API key pool and cloud Claude. Other providers are opt-in per event."""


@dataclass(frozen=True)
class ModelDecision:
    model: str | None
    """The model to request upstream, or ``None``: refuse."""
    mapped_from: str | None = None
    """The requested model, when it was replaced by the default."""


@dataclass(frozen=True)
class Clearance:
    """What an other provider's passing capability tests cover."""

    fingerprint: str
    """``UpstreamSpec.fingerprint()`` of the configuration that was tested."""
    models: frozenset[str]
    """Served model ids that passed with that configuration."""


@dataclass(frozen=True)
class RoutingPolicy:
    allowed_models: tuple[str, ...] = ("claude-*",)
    default_model: str | None = None
    cooldown_seconds: float = 30.0
    tiers: tuple[tuple[str, ...], ...] = ()
    """Upstream names per tier, primary first. Empty: each upstream's own ``tier``."""
    allowed_types: frozenset[UpstreamType] = DEFAULT_ALLOWED_TYPES
    cleared_providers: Mapping[str, Clearance] = field(default_factory=dict)
    """``other_provider`` upstreams with passing capability tests, and what those covered
    (filled by the policy source from ``upstream_capability_tests``)."""
    event_id: uuid.UUID | None = None
    """The event this policy belongs to; ``None`` for the default policy."""

    def allows(self, model: str) -> bool:
        if not valid_model_id(model):  # no pattern can admit a path or a control character
            return False
        return any(fnmatch.fnmatchcase(model, pattern) for pattern in self.allowed_models)

    def resolve_model(self, requested: str) -> ModelDecision:
        if requested and self.allows(requested):
            return ModelDecision(requested)
        if self.default_model:
            return ModelDecision(self.default_model, mapped_from=requested or None)
        return ModelDecision(None)

    def refusal(self, spec: UpstreamSpec, requested: str | None = None) -> str | None:
        """Why ``spec`` may not serve this event (a request for ``requested``, when given),
        or ``None`` when it may."""
        if spec.type not in self.allowed_types:
            return f"{spec.type.value} upstreams are not allowed for this event"
        if self.tiers and not any(spec.name in tier for tier in self.tiers):
            return "not in this event's routing tiers"
        if spec.type is UpstreamType.OTHER_PROVIDER:
            if not spec.capabilities.meets_claude_code():
                return f"capability level {spec.capabilities.level()!r} can't run Claude Code"
            clearance = self.cleared_providers.get(spec.name)
            if clearance is None or clearance.fingerprint != spec.fingerprint():
                return "its capability test has not passed for its current configuration"
            if requested is not None:
                served = spec.served_model(requested)
                if served not in clearance.models:
                    return f"its capability test did not cover the model {served}"
        return None

    def admits(self, spec: UpstreamSpec, requested: str | None = None) -> bool:
        return self.refusal(spec, requested) is None

    def tier_groups(
        self, specs: Iterable[UpstreamSpec], requested: str | None = None
    ) -> list[list[UpstreamSpec]]:
        """``specs`` the policy admits (for ``requested``), grouped into tiers in failover
        order."""
        admitted = [s for s in specs if self.admits(s, requested)]
        if self.tiers:
            by_name = {s.name: s for s in admitted}
            groups = [[by_name[n] for n in tier if n in by_name] for tier in self.tiers]
            return [g for g in groups if g]
        admitted.sort(key=lambda s: (s.tier, s.name))
        return [list(g) for _, g in groupby(admitted, key=lambda s: s.tier)]


def parse_tiers(raw: Sequence[Sequence[str]] | None) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(str(n) for n in tier) for tier in raw or () if tier)


class PolicySource(Protocol):
    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy: ...


class StaticPolicySource:
    def __init__(self, policy: RoutingPolicy) -> None:
        self.policy = policy

    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy:
        return self.policy
