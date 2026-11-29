"""Extension point: design gateway usage on the console overview (OPS-01 "design usage").

The design gateway (E10) doesn't exist yet, so every team's ``design`` is null and the console
shows "—". When it lands, it registers one provider, from its own module, without editing the
overview::

    from pathcreators.console_overview.design import set_design_usage_provider

    async def design_usage(db, event, teams):  # one batched read for the whole event
        ...
        return {team.id: OverviewAIUsageOut(...) for team in teams}

    set_design_usage_provider(design_usage)

The provider is called **once per event** with every team on the overview, so it must read in
bulk (no query per team). Teams it leaves out show "—".
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.console_overview.schemas import OverviewAIUsageOut
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team

DesignUsageProvider = Callable[
    [AsyncSession, Event, Sequence[Team]], Awaitable[Mapping[uuid.UUID, OverviewAIUsageOut]]
]

_provider: DesignUsageProvider | None = None


def set_design_usage_provider(provider: DesignUsageProvider | None) -> None:
    """Register the design gateway's usage reader (None removes it, for tests)."""
    global _provider
    _provider = provider


async def design_usage(
    db: AsyncSession, event: Event, teams: Sequence[Team]
) -> Mapping[uuid.UUID, OverviewAIUsageOut]:
    """Each team's design usage, or nothing while no design gateway is registered."""
    if _provider is None or not teams:
        return {}
    return await _provider(db, event, teams)
