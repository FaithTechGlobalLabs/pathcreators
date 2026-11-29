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
from pathcreators.domain.upstreams.spec import Capabilities, UpstreamSpec, parse_upstream_type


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
    )
    row = Upstream(
        id=uuid.uuid4(),
        name=spec.name,
        type=spec.type.value,
        base_url=spec.base_url,
        credential_id=spec.credential_id,
        enabled=True,
        tier=spec.tier,
        models=list(spec.models),
        model_map=dict(spec.model_map),
        capabilities=spec.capabilities.to_dict(),
        limits={},
        settings={},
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
