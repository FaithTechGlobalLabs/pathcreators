"""Routing policies per event and capability test results (GW-13, GW-15, ADR-008, ADR-010).

* ``put_policy`` / ``delete_policy``: an event's routing policy, validated before it is stored:
  known upstream types only (``subscription`` is refused, ADR-010), tier names that exist,
  each upstream in at most one tier, and **no other provider without a passing capability
  test for its current configuration** (``CapabilityTestRequiredError``, GW-15).
* ``record_capability_test``: stores one run of the scripted Claude Code build task.
* ``cleared_providers``: per other provider, the served models whose latest test with its
  current configuration passed (each mapped model needs its own run). ``mock`` results (a
  scripted mock upstream) count only outside staging and production.
* ``load_policy``: what the gateway routes on for one event.

Every change is audited (``routing.*``, ``upstream.capability_tested``).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.upstreams.models import CapabilityTestRow, RoutingPolicyRow, Upstream
from pathcreators.domain.upstreams.spec import (
    UpstreamSpec,
    UpstreamType,
    parse_upstream_type,
    valid_model_id,
    valid_model_pattern,
)
from pathcreators.gateway.providers.policy import (
    DEFAULT_ALLOWED_TYPES,
    Clearance,
    RoutingPolicy,
    parse_tiers,
)

MAX_TIERS = 10
MAX_MODEL_PATTERNS = 50


class PolicyError(ValueError):
    """A policy that can't be stored. ``field`` names the offending input."""

    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(message)
        self.field = field


class CapabilityTestRequiredError(PolicyError):
    def __init__(self, names: Sequence[str]) -> None:
        super().__init__(
            f"{', '.join(names)} can't serve this event yet: an other provider needs a passing "
            "capability test for its current configuration first (GW-15). Run "
            "`python -m pathcreators.gateway.providers.captest <name>`.",
            "tiers",
        )
        self.names = list(names)


@dataclass(frozen=True)
class CapabilityStatus:
    upstream: str
    passed: bool
    current: bool
    """The latest result was made with the upstream's current configuration."""
    task: str
    ran_at: datetime
    served_model: str
    claude_code_version: str
    results: Mapping[str, Any]

    @property
    def clears(self) -> bool:
        return self.passed and self.current


async def capability_status(db: AsyncSession) -> dict[str, CapabilityStatus]:
    """The latest capability test per upstream, judged against its current configuration."""
    upstreams = {u.id: u for u in (await db.execute(select(Upstream))).scalars()}
    rows = (
        await db.execute(select(CapabilityTestRow).order_by(CapabilityTestRow.ran_at.desc()))
    ).scalars()
    out: dict[str, CapabilityStatus] = {}
    for row in rows:
        upstream = upstreams.get(row.upstream_id)
        if upstream is None or upstream.name in out:
            continue
        out[upstream.name] = CapabilityStatus(
            upstream=upstream.name,
            passed=row.passed,
            current=row.fingerprint == upstream.spec().fingerprint(),
            task=row.task,
            ran_at=row.ran_at,
            served_model=row.served_model,
            claude_code_version=row.claude_code_version,
            results=row.results,
        )
    return out


async def cleared_providers(db: AsyncSession, *, accept_mock: bool) -> dict[str, Clearance]:
    """Other providers allowed to serve (when an event also allows the type), each with the
    configuration fingerprint and the served models its passing tests covered. Per served
    model, the latest run made with the upstream's current configuration decides."""
    upstreams = {
        u.id: u.spec()
        for u in (await db.execute(select(Upstream))).scalars()
        if u.type == UpstreamType.OTHER_PROVIDER.value
    }
    rows = (
        await db.execute(
            select(CapabilityTestRow)
            .where(CapabilityTestRow.upstream_id.in_(list(upstreams)))
            .order_by(CapabilityTestRow.ran_at.desc())
        )
    ).scalars()
    decided: set[tuple[uuid.UUID, str]] = set()
    passed: dict[uuid.UUID, set[str]] = {}
    for row in rows:
        spec = upstreams[row.upstream_id]
        if row.fingerprint != spec.fingerprint() or not (accept_mock or row.task == "real"):
            continue
        key = (row.upstream_id, row.served_model)
        if key in decided:
            continue
        decided.add(key)
        if row.passed:
            passed.setdefault(row.upstream_id, set()).add(row.served_model)
    return {
        upstreams[uid].name: Clearance(upstreams[uid].fingerprint(), frozenset(models))
        for uid, models in passed.items()
    }


async def record_capability_test(
    db: AsyncSession,
    upstream: Upstream,
    *,
    passed: bool,
    task: str,
    served_model: str,
    claude_code_version: str,
    results: Mapping[str, Any],
    ran_at: datetime,
    actor: audit.Actor,
    fingerprint: str | None = None,
) -> CapabilityTestRow:
    """``fingerprint``: of the configuration **actually tested** (the run may have started
    before an admin changed the upstream); defaults to the current one."""
    if task not in ("real", "mock"):
        raise ValueError("task must be 'real' or 'mock'")
    row = CapabilityTestRow(
        id=uuid.uuid4(),
        upstream_id=upstream.id,
        upstream_name=upstream.name,
        fingerprint=fingerprint or upstream.spec().fingerprint(),
        served_model=served_model[:100],
        passed=passed,
        task=task,
        claude_code_version=claude_code_version[:64],
        results=dict(results),
        ran_at=ran_at,
    )
    db.add(row)
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="upstream.capability_tested",
        target_type="upstream",
        target_id=upstream.id,
        details={"name": upstream.name, "passed": passed, "task": task},
    )
    return row


def policy_of(
    row: RoutingPolicyRow | None, defaults: RoutingPolicy, cleared: Mapping[str, Clearance]
) -> RoutingPolicy:
    if row is None:
        return RoutingPolicy(
            allowed_models=defaults.allowed_models,
            default_model=defaults.default_model,
            cooldown_seconds=defaults.cooldown_seconds,
            allowed_types=defaults.allowed_types,
            cleared_providers=cleared,
        )
    return RoutingPolicy(
        allowed_models=tuple(row.allowed_models or ()),
        default_model=row.default_model,
        cooldown_seconds=defaults.cooldown_seconds,
        tiers=parse_tiers(row.tiers),
        allowed_types=frozenset(parse_upstream_type(t) for t in row.allowed_types or ()),
        cleared_providers=cleared,
        event_id=row.event_id,
    )


async def get_policy_row(db: AsyncSession, event_id: uuid.UUID) -> RoutingPolicyRow | None:
    return (
        await db.execute(select(RoutingPolicyRow).where(RoutingPolicyRow.event_id == event_id))
    ).scalar_one_or_none()


async def load_policy(
    db: AsyncSession,
    event_id: uuid.UUID | None,
    defaults: RoutingPolicy,
    *,
    accept_mock: bool,
    cleared: Mapping[str, Clearance] | None = None,
) -> RoutingPolicy:
    """``cleared``: the clearances, when the caller already has them (they are the same for
    every event, so the gateway loads them once per reload)."""
    row = await get_policy_row(db, event_id) if event_id is not None else None
    if cleared is None:
        cleared = await cleared_providers(db, accept_mock=accept_mock)
    return policy_of(row, defaults, cleared)


def _clean_patterns(values: Iterable[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        value = str(value).strip()
        if not value or len(value) > 100 or not valid_model_pattern(value):
            raise PolicyError(
                f"{value!r} is not a model pattern: use letters, digits, . _ : @ - and *",
                "allowed_models",
            )
        if value not in out:
            out.append(value)
    if not out:
        raise PolicyError("allow at least one model (for example claude-*)", "allowed_models")
    if len(out) > MAX_MODEL_PATTERNS:
        raise PolicyError(f"at most {MAX_MODEL_PATTERNS} model patterns", "allowed_models")
    return out


async def put_policy(
    db: AsyncSession,
    event_id: uuid.UUID,
    *,
    tiers: Sequence[Sequence[str]],
    allowed_models: Sequence[str],
    default_model: str | None,
    allowed_types: Sequence[str],
    accept_mock: bool,
    actor: audit.Actor,
) -> RoutingPolicyRow:
    """Create or replace an event's policy. Raises ``PolicyError`` (or its subclass
    ``CapabilityTestRequiredError``) and ``UnsupportedUpstreamTypeError`` (a ``ValueError``)."""
    types: list[str] = []
    for value in allowed_types:
        parsed = parse_upstream_type(value).value  # refuses subscription (ADR-010)
        if parsed not in types:
            types.append(parsed)
    if not types:
        raise PolicyError("allow at least one upstream type", "allowed_types")
    patterns = _clean_patterns(allowed_models)
    default = (default_model or "").strip() or None
    if default is not None and not valid_model_id(default):
        raise PolicyError("the default model is not a valid model id", "default_model")

    clean_tiers = [[str(n).strip() for n in tier if str(n).strip()] for tier in tiers]
    clean_tiers = [t for t in clean_tiers if t]
    if len(clean_tiers) > MAX_TIERS:
        raise PolicyError(f"at most {MAX_TIERS} tiers", "tiers")
    names = [n for tier in clean_tiers for n in tier]
    if len(set(names)) != len(names):
        raise PolicyError("each upstream can be in one tier only", "tiers")
    upstreams: dict[str, UpstreamSpec] = {
        u.name: u.spec() for u in (await db.execute(select(Upstream))).scalars()
    }
    missing = [n for n in names if n not in upstreams]
    if missing:
        raise PolicyError(f"there's no upstream named {', '.join(missing)}", "tiers")
    wrong_type = [n for n in names if upstreams[n].type.value not in types]
    if wrong_type:
        raise PolicyError(
            f"{', '.join(wrong_type)}: its type is not in this policy's allowed types", "tiers"
        )
    cleared = await cleared_providers(db, accept_mock=accept_mock)
    others = [n for n in names if upstreams[n].type is UpstreamType.OTHER_PROVIDER]
    unsuitable = [n for n in others if not upstreams[n].capabilities.meets_claude_code()]
    if unsuitable:
        raise PolicyError(
            f"{', '.join(unsuitable)} can't run Claude Code (capability level below "
            "'claude_code': it needs tool use, streaming and a large context window)",
            "tiers",
        )
    uncleared = [
        n
        for n in others
        if n not in cleared or cleared[n].fingerprint != upstreams[n].fingerprint()
    ]
    if uncleared:
        raise CapabilityTestRequiredError(uncleared)

    row = await get_policy_row(db, event_id)
    created = row is None
    if row is None:
        row = RoutingPolicyRow(id=uuid.uuid4(), event_id=event_id)
        db.add(row)
    row.tiers = clean_tiers
    row.allowed_models = patterns
    row.default_model = default
    row.allowed_types = types
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="routing.policy_created" if created else "routing.policy_changed",
        target_type="routing_policy",
        target_id=row.id,
        event_id=event_id,
        details={"tiers": clean_tiers, "allowed_types": types, "allowed_models": patterns},
    )
    return row


async def delete_policy(db: AsyncSession, event_id: uuid.UUID, *, actor: audit.Actor) -> bool:
    row = await get_policy_row(db, event_id)
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="routing.policy_removed",
        target_type="routing_policy",
        target_id=row.id,
        event_id=event_id,
        details={},
    )
    return True


def default_types() -> list[str]:
    return sorted(t.value for t in DEFAULT_ALLOWED_TYPES)
