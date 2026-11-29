"""Team decisions reach the orchestrator through the outbox (E05.S4).

Each handler only writes the desired state in the dispatcher's transaction (it never commits:
the dispatcher commits it with the delivery record) and re-reads the team's current status,
because a retried event can arrive after a later one. The worker's orchestrator then builds or
removes the namespace and database. Post-event close is E13, not these.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.orchestrator.framework import service
from pathcreators.outbox import DomainEvent, subscriber


@subscriber("team.approved", name="team-environment-provision")
async def provision(db: AsyncSession, event: DomainEvent) -> None:
    await service.ensure_environment(db, UUID(str(event.payload["team_id"])))


@subscriber("team.withdrawn", "team.rejected", name="team-environment-remove")
async def remove(db: AsyncSession, event: DomainEvent) -> None:
    await service.request_removal(db, UUID(str(event.payload["team_id"])))
