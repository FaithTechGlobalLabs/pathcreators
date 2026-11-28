"""Will the upstreams cope? The capacity estimate for an event (EVT-02).

The estimate compares the expected load with the upstream capacity for Claude (AI) and
Mobbin (design). It never blocks a save: it warns, on save and on the event page.

Quotas are per team for the whole event, so for an event with ``T`` teams of up to ``B``
people, with AI access open for ``H`` hours (at least 1, see ``validation.py``):

=========================  =========================================  ==========================
Measure                    Expected load (per event)                   Capacity
=========================  =========================================  ==========================
AI tokens per hour         ``T x AI tokens per team / H x peak``      tokens per hour
AI requests per hour       ``T x AI requests per team / H x peak``    requests per hour
Builders at the same time  ``T x B`` (every member building)          concurrent builders
Design calls per hour      ``T x design calls per team / H x peak``   design calls per hour
=========================  =========================================  ==========================

``peak`` (``PATHCREATORS_CAPACITY_PEAK_FACTOR``, default 2) allows for the busiest hour being
busier than the average one. Events whose AI access overlaps share the same upstreams (D-04),
so their loads are **added up**: the estimate assumes they are all busy at once.

A capacity of 0 (or less) means "no capacity": the check is ``no_capacity``, a warning, and
never a division by zero.

Where capacity comes from is pluggable. Today it is configuration
(``SettingsCapacityProvider``, see ``settings.py``). The upstream pool (E06.S2) or the admin
capacity screens (E12.S4) plug in their own provider without editing this file::

    from pathcreators.domain.events.capacity import UpstreamCapacity, set_capacity_provider

    class PoolCapacity:
        async def upstream_capacity(self, db: AsyncSession) -> UpstreamCapacity:
            ...  # sum the healthy upstreams' limits

    set_capacity_provider(PoolCapacity())
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.settings import EventSettings
from pathcreators.settings import get_settings


@dataclass(frozen=True)
class UpstreamCapacity:
    """What the upstreams can serve. ``None`` means not known (not configured)."""

    ai_tokens_per_hour: int | None = None
    ai_requests_per_hour: int | None = None
    ai_concurrent_builders: int | None = None
    design_requests_per_hour: int | None = None
    source: str = "settings"
    """Where the numbers came from, shown to managers (``settings``, ``upstream pool``...)."""


class CapacityProvider(Protocol):
    async def upstream_capacity(self, db: AsyncSession) -> UpstreamCapacity: ...


class SettingsCapacityProvider:
    """Capacity from configuration (``EventSettings``)."""

    async def upstream_capacity(self, db: AsyncSession) -> UpstreamCapacity:
        settings = get_settings(EventSettings)
        return UpstreamCapacity(
            ai_tokens_per_hour=settings.capacity_ai_tokens_per_hour,
            ai_requests_per_hour=settings.capacity_ai_requests_per_hour,
            ai_concurrent_builders=settings.capacity_ai_concurrent_builders,
            design_requests_per_hour=settings.capacity_design_requests_per_hour,
            source="settings",
        )


_provider: CapacityProvider = SettingsCapacityProvider()


def set_capacity_provider(provider: CapacityProvider) -> None:
    """Use ``provider`` for every capacity estimate from now on."""
    global _provider  # one process-wide provider, like the event role sources
    _provider = provider


def reset_capacity_provider() -> None:
    """Go back to configuration (for tests)."""
    set_capacity_provider(SettingsCapacityProvider())


def get_capacity_provider() -> CapacityProvider:
    return _provider


def peak_factor() -> float:
    return get_settings(EventSettings).capacity_peak_factor


class Service(StrEnum):
    AI = "ai"
    DESIGN = "design"


class Measure(StrEnum):
    TOKENS_PER_HOUR = "tokens_per_hour"
    REQUESTS_PER_HOUR = "requests_per_hour"
    CONCURRENT_BUILDERS = "concurrent_builders"


class CheckStatus(StrEnum):
    OK = "ok"
    OVER = "over"
    NO_CAPACITY = "no_capacity"
    """Capacity is configured as 0 (or less): any load is too much."""
    UNKNOWN = "unknown"


class EstimateStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class EventLoad:
    """The parts of an event that drive load."""

    max_teams: int
    max_team_size: int
    quota_ai_tokens: int
    quota_ai_requests: int
    quota_design_requests: int
    window_hours: float

    def per_hour(self, quota: int) -> float:
        # Validation keeps windows at 1 hour or more; the floor only guards bad data.
        return self.max_teams * quota / max(self.window_hours, 1.0)


@dataclass(frozen=True)
class CapacityCheck:
    service: Service
    measure: Measure
    expected: int
    available: int | None
    status: CheckStatus

    @property
    def percent(self) -> int | None:
        """Expected load as a percentage of capacity (rounded up); None without capacity."""
        if self.available is None or self.available <= 0:
            return None
        return -(-self.expected * 100 // self.available)


@dataclass(frozen=True)
class CapacityEstimate:
    status: EstimateStatus
    checks: tuple[CapacityCheck, ...]
    source: str
    peak_factor: float
    overlapping_events: int
    """Other events whose AI access overlaps this one; their load is included."""

    @property
    def over(self) -> tuple[CapacityCheck, ...]:
        return tuple(
            c for c in self.checks if c.status in (CheckStatus.OVER, CheckStatus.NO_CAPACITY)
        )


def _check(
    service: Service, measure: Measure, expected: float, available: int | None
) -> CapacityCheck:
    load = math.ceil(expected)
    if available is None:
        status = CheckStatus.UNKNOWN
    elif available <= 0:
        status = CheckStatus.NO_CAPACITY
    elif load > available:
        status = CheckStatus.OVER
    else:
        status = CheckStatus.OK
    return CapacityCheck(service, measure, load, available, status)


def estimate(
    load: EventLoad,
    capacity: UpstreamCapacity,
    *,
    peak: float = 1.0,
    overlapping: Sequence[EventLoad] = (),
) -> CapacityEstimate:
    """Compare ``load`` (plus ``overlapping`` events' loads) with ``capacity``.

    A measure is checked only if this event uses it (a per-team quota of 0 switches a service
    off for the event); overlapping events then add their share of that measure.
    """
    everyone = (load, *overlapping)
    checks: list[CapacityCheck] = []

    def volume(service: Service, measure: Measure, quota: str, per_hour: int | None) -> None:
        if getattr(load, quota) > 0:
            total = sum(e.per_hour(getattr(e, quota)) for e in everyone) * peak
            checks.append(_check(service, measure, total, per_hour))

    volume(Service.AI, Measure.TOKENS_PER_HOUR, "quota_ai_tokens", capacity.ai_tokens_per_hour)
    volume(
        Service.AI, Measure.REQUESTS_PER_HOUR, "quota_ai_requests", capacity.ai_requests_per_hour
    )
    if load.quota_ai_tokens > 0 or load.quota_ai_requests > 0:
        builders = sum(
            e.max_teams * e.max_team_size
            for e in everyone
            if e.quota_ai_tokens > 0 or e.quota_ai_requests > 0
        )
        checks.append(
            _check(
                Service.AI,
                Measure.CONCURRENT_BUILDERS,
                builders,
                capacity.ai_concurrent_builders,
            )
        )
    volume(
        Service.DESIGN,
        Measure.REQUESTS_PER_HOUR,
        "quota_design_requests",
        capacity.design_requests_per_hour,
    )

    statuses = {c.status for c in checks}
    if statuses & {CheckStatus.OVER, CheckStatus.NO_CAPACITY}:
        status = EstimateStatus.WARNING
    elif CheckStatus.UNKNOWN in statuses:
        status = EstimateStatus.UNKNOWN
    else:
        status = EstimateStatus.OK
    return CapacityEstimate(
        status=status,
        checks=tuple(checks),
        source=capacity.source,
        peak_factor=peak,
        overlapping_events=len(overlapping),
    )
