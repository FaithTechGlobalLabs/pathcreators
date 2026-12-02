"""Read and change upstream records. Every change is audited (``upstream.*``).

The gateway reads upstreams through an ``UpstreamSource``: ``DbUpstreamSource`` in
production, ``StaticUpstreamSource`` in tests and the local Claude Code demo. The gateway
re-reads the source every ``gateway_upstream_refresh_seconds`` (30 s by default), so an
admin's change applies within a minute without a deploy (GW-12, GW-13).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.upstreams.models import Upstream
from pathcreators.domain.upstreams.spec import (
    AWS_REGION,
    CLOUD_PROVIDERS,
    GCP_PROJECT,
    GCP_REGION,
    Capabilities,
    UpstreamSpec,
    UpstreamType,
    parse_upstream_type,
)

EDITABLE_FIELDS = frozenset(
    {
        "base_url",
        "credential_id",
        "enabled",
        "tier",
        "models",
        "model_map",
        "capabilities",
        "limits",
        "settings",
    }
)


class UpstreamNotFoundError(LookupError):
    pass


def cloud_settings_problem(spec: UpstreamSpec) -> str | None:
    """What is wrong with a cloud upstream's region / project, or ``None``."""
    from urllib.parse import urlsplit

    region = str(spec.settings.get("region", ""))
    if spec.provider == "bedrock":
        if not AWS_REGION.fullmatch(region):
            return "settings.region must be an AWS region such as us-east-1"
        host = (urlsplit(spec.base_url).hostname or "").lower()
        if host.endswith(".amazonaws.com") and f".{region}." not in f".{host}":
            return f"base_url is not in region {region}"
    if spec.provider == "vertex":
        if not GCP_REGION.fullmatch(region):
            return "settings.region must be a Vertex region such as us-east5, or global"
        if not GCP_PROJECT.fullmatch(str(spec.settings.get("project", ""))):
            return "settings.project must be a Google Cloud project id"
    return None


def validate_adapter_settings(spec: UpstreamSpec) -> None:
    """The non-secret settings an adapter needs (raises ``ValueError`` with a plain message)."""
    if spec.type is UpstreamType.ANTHROPIC_API:
        from pathcreators.gateway.providers.settings import (
            GatewayProviderSettings,
            anthropic_host_problem,
        )
        from pathcreators.settings import Environment, get_settings

        local = get_settings().environment in (Environment.LOCAL, Environment.TEST)
        hosts = get_settings(GatewayProviderSettings).anthropic_hosts()
        problem = anthropic_host_problem(spec.base_url, hosts, local=local)
        if problem:
            raise ValueError(f"upstream {spec.name}: {problem}")
    if spec.type is UpstreamType.CLOUD_CLAUDE:
        if spec.provider not in CLOUD_PROVIDERS:
            raise ValueError(
                f"upstream {spec.name}: cloud Claude needs settings.provider = "
                f"{' or '.join(CLOUD_PROVIDERS)}"
            )
        problem = cloud_settings_problem(spec)
        if problem:
            raise ValueError(f"upstream {spec.name}: {problem}")
    if spec.type is UpstreamType.OTHER_PROVIDER and spec.provider != "openai":
        raise ValueError(
            f"upstream {spec.name}: only OpenAI-compatible providers (settings.provider = "
            "openai) can be translated so far"
        )
    for key, value in spec.limits.items():
        if not isinstance(value, int) or value < 0:
            raise ValueError(f"upstream {spec.name}: limit {key} must be a whole number")


class UpstreamSource(Protocol):
    async def load(self) -> list[UpstreamSpec]: ...


class StaticUpstreamSource:
    """A fixed list (tests, local demo)."""

    def __init__(self, specs: Sequence[UpstreamSpec]) -> None:
        self.specs = list(specs)

    async def load(self) -> list[UpstreamSpec]:
        return list(self.specs)


class DbUpstreamSource:
    """Upstreams from the ``upstreams`` table."""

    def __init__(self, session: Callable[[], AbstractAsyncContextManager[AsyncSession]]) -> None:
        self._session = session

    async def load(self) -> list[UpstreamSpec]:
        async with self._session() as db:
            return await list_upstreams(db)


async def list_upstreams(db: AsyncSession) -> list[UpstreamSpec]:
    rows = (await db.execute(select(Upstream).order_by(Upstream.tier, Upstream.name))).scalars()
    return [row.spec() for row in rows]


async def register_upstream(
    db: AsyncSession,
    *,
    name: str,
    type: str,
    base_url: str,
    credential_id: uuid.UUID | None,
    tier: int = 1,
    models: Sequence[str] = (),
    model_map: Mapping[str, str] | None = None,
    capabilities: Mapping[str, Any] | None = None,
    limits: Mapping[str, int] | None = None,
    settings: Mapping[str, str] | None = None,
    enabled: bool = True,
    actor: audit.Actor,
) -> Upstream:
    """Add an upstream. Raises ``UnsupportedUpstreamTypeError`` for ``subscription`` or anything
    that is not one of the three types, and ``ValueError`` for malformed data."""
    upstream_type = parse_upstream_type(type)
    spec = UpstreamSpec(  # validates name, URL, tier and capabilities before touching the DB
        name=name,
        type=upstream_type,
        base_url=base_url,
        credential_id=credential_id,
        tier=tier,
        models=tuple(models),
        model_map=dict(model_map or {}),
        capabilities=Capabilities.from_dict(capabilities),
        limits=dict(limits or {}),
        settings=dict(settings or {}),
    )
    validate_adapter_settings(spec)
    row = Upstream(
        id=uuid.uuid4(),
        name=spec.name,
        type=spec.type.value,
        base_url=spec.base_url,
        credential_id=spec.credential_id,
        enabled=enabled,
        tier=spec.tier,
        models=list(spec.models),
        model_map=dict(spec.model_map),
        capabilities=spec.capabilities.to_dict(),
        limits=dict(spec.limits),
        settings=dict(spec.settings),
    )
    db.add(row)
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="upstream.registered",
        target_type="upstream",
        target_id=row.id,
        details={"name": spec.name, "type": spec.type.value, "tier": spec.tier},
    )
    return row


async def set_upstream_enabled(
    db: AsyncSession, name: str, enabled: bool, *, actor: audit.Actor
) -> Upstream | None:
    row = (await db.execute(select(Upstream).where(Upstream.name == name))).scalar_one_or_none()
    if row is None:
        return None
    if row.enabled != enabled:
        row.enabled = enabled
        await db.flush()
        await audit.record(
            db,
            actor=actor,
            action="upstream.enabled" if enabled else "upstream.disabled",
            target_type="upstream",
            target_id=row.id,
            details={"name": name},
        )
    return row


async def get_upstream(db: AsyncSession, name: str) -> Upstream:
    row = (await db.execute(select(Upstream).where(Upstream.name == name))).scalar_one_or_none()
    if row is None:
        raise UpstreamNotFoundError(name)
    return row


async def update_upstream(
    db: AsyncSession, name: str, changes: Mapping[str, Any], *, actor: audit.Actor
) -> Upstream:
    """Change an upstream's editable fields (the name and type are fixed: register a new
    upstream instead). Validated as a whole before anything is written. The audit entry
    names the fields that changed, never their values (only whether it is now enabled); a change
    of ``enabled`` alone is recorded as ``upstream.enabled`` or ``upstream.disabled``."""
    unknown = set(changes) - EDITABLE_FIELDS
    if unknown:
        raise ValueError(f"these fields can't be changed: {', '.join(sorted(unknown))}")
    row = await get_upstream(db, name)
    current = row.spec()
    capabilities = current.capabilities
    if "capabilities" in changes:
        capabilities = Capabilities.from_dict(
            {**current.capabilities.to_dict(), **dict(changes["capabilities"])}
        )
    spec = UpstreamSpec(  # validates the whole result
        name=current.name,
        type=current.type,
        base_url=str(changes.get("base_url", current.base_url)),
        credential_id=changes.get("credential_id", current.credential_id),
        enabled=bool(changes.get("enabled", current.enabled)),
        tier=int(changes.get("tier", current.tier)),
        models=tuple(changes.get("models", current.models)),
        model_map=dict(changes.get("model_map", current.model_map)),
        capabilities=capabilities,
        limits=dict(changes.get("limits", current.limits)),
        settings=dict(changes.get("settings", current.settings)),
    )
    validate_adapter_settings(spec)
    changed = sorted(k for k in changes if getattr(spec, k) != getattr(current, k))
    if not changed:
        return row
    row.base_url = spec.base_url
    row.credential_id = spec.credential_id
    row.enabled = spec.enabled
    row.tier = spec.tier
    row.models = list(spec.models)
    row.model_map = dict(spec.model_map)
    row.capabilities = spec.capabilities.to_dict()
    row.limits = dict(spec.limits)
    row.settings = dict(spec.settings)
    await db.flush()
    details: dict[str, Any] = {"name": name, "changed": changed}
    action = "upstream.updated"
    if changed == ["enabled"]:  # only switched on or off: say which (#43)
        action = "upstream.enabled" if spec.enabled else "upstream.disabled"
        details = {"name": name}
    elif "enabled" in changed:
        details["enabled"] = spec.enabled
    await audit.record(
        db,
        actor=actor,
        action=action,
        target_type="upstream",
        target_id=row.id,
        details=details,
    )
    return row


async def delete_upstream(db: AsyncSession, name: str, *, actor: audit.Actor) -> None:
    """Remove an upstream and take it out of every routing policy's tiers."""
    from pathcreators.domain.upstreams.models import RoutingPolicyRow

    row = await get_upstream(db, name)
    for policy in (await db.execute(select(RoutingPolicyRow))).scalars():
        tiers = [[n for n in tier if n != name] for tier in policy.tiers or []]
        tiers = [t for t in tiers if t]
        if tiers != policy.tiers:
            policy.tiers = tiers
    await db.delete(row)
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="upstream.removed",
        target_type="upstream",
        target_id=row.id,
        details={"name": name},
    )
