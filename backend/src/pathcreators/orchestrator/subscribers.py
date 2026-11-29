"""Team decisions reach the orchestrator through the outbox (E05.S4).

Each handler only writes the desired state in the dispatcher's transaction (it never commits:
the dispatcher commits it with the delivery record) and re-reads the team's current status,
because a retried event can arrive after a later one. The worker's orchestrator then builds or
removes the namespace and database.

``event.access_closed`` (E13.S1's cut-off) starts the close policy (E13.S2): it only queues the
event's teams, and each team's job closes its environment under the team's lock. The sweep
does the same for any team this misses.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, union
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.team_repos.models import TeamRepository


@subscriber("team.approved", name="team-environment-provision")
async def provision(db: AsyncSession, event: DomainEvent) -> None:
    await service.ensure_environment(db, UUID(str(event.payload["team_id"])))


@subscriber("team.withdrawn", "team.rejected", name="team-environment-remove")
async def remove(db: AsyncSession, event: DomainEvent) -> None:
    await service.request_removal(db, UUID(str(event.payload["team_id"])))


@subscriber("event.access_closed", name="team-environment-close")
async def close(db: AsyncSession, event: DomainEvent) -> None:
    event_id = UUID(str(event.payload["event_id"]))
    teams = await db.scalars(
        union(
            select(TeamEnvironment.team_id).where(TeamEnvironment.event_id == event_id),
            select(TeamRepository.team_id).where(
                TeamRepository.event_id == event_id, TeamRepository.github_id.is_not(None)
            ),
        )
    )
    for team_id in teams.all():
        service.queue_after_commit(db, team_id)
