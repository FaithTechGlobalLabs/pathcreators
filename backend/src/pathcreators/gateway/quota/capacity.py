"""Upstream capacity for the event estimate, from the upstream pool (EVT-02, GW-06, GW-12).

Each upstream may declare its account's limits as data (``upstreams.limits``:
``requests_per_minute``, ``tokens_per_minute``, ``concurrency``). ``PoolCapacityProvider``
adds them up over the **enabled** upstreams (failover tiers included: their capacity is real
headroom) and hands the events estimate per-hour figures. A measure no upstream declares
falls back to configuration (``EventSettings``), so a half-filled pool never reads as "no
capacity". With nothing declared at all, the estimate is exactly the configured one.

Registered for the API process when ``pathcreators.api.ai_usage`` is imported (router
discovery), through the events extension point ``set_capacity_provider``.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.capacity import SettingsCapacityProvider, UpstreamCapacity
from pathcreators.domain.upstreams.service import list_upstreams
from pathcreators.domain.upstreams.spec import UpstreamSpec


def _sum(specs: Iterable[UpstreamSpec], key: str, factor: int = 1) -> int | None:
    values = [int(s.limits[key]) * factor for s in specs if key in s.limits]
    return sum(values) if values else None


def pool_capacity(specs: Iterable[UpstreamSpec], fallback: UpstreamCapacity) -> UpstreamCapacity:
    enabled = [s for s in specs if s.enabled]
    tokens = _sum(enabled, "tokens_per_minute", 60)
    requests = _sum(enabled, "requests_per_minute", 60)
    concurrency = _sum(enabled, "concurrency")
    if tokens is None and requests is None and concurrency is None:
        return fallback
    return UpstreamCapacity(
        ai_tokens_per_hour=tokens if tokens is not None else fallback.ai_tokens_per_hour,
        ai_requests_per_hour=requests if requests is not None else fallback.ai_requests_per_hour,
        ai_concurrent_builders=(
            concurrency if concurrency is not None else fallback.ai_concurrent_builders
        ),
        design_requests_per_hour=fallback.design_requests_per_hour,
        source="upstream pool",
    )


class PoolCapacityProvider:
    def __init__(self) -> None:
        self._settings = SettingsCapacityProvider()

    async def upstream_capacity(self, db: AsyncSession) -> UpstreamCapacity:
        fallback = await self._settings.upstream_capacity(db)
        return pool_capacity(await list_upstreams(db), fallback)
