"""Membership changes reach the team repository (GIT-04, outbox subscribers).

Database only, as the outbox asks: each records what changed and asks the sync job
(``sync.teams_to_sync``, every ``team_repo_sync_interval_seconds``) to look at the team, which
then invites or removes on GitHub within the minute. A member who leaves or is removed is
marked ``removing`` at once, so the team page shows it and a late webhook knows it was us.

Usernames verified later are back-filled by the same job: it compares the team's verified
GitHub ids with the invitations on every run (the intake emits no event for that).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.team_repos.models import CollaboratorStatus, TeamRepoCollaborator
from pathcreators.team_repos.queries import repository_of


@subscriber("team.member_left", "team.member_removed", name="team-repository-member-left")
async def member_left(db: AsyncSession, event: DomainEvent) -> None:
    repo = await repository_of(db, uuid.UUID(str(event.payload["team_id"])))
    if repo is None:
        return
    await db.execute(
        update(TeamRepoCollaborator)
        .where(
            TeamRepoCollaborator.repository_id == repo.id,
            TeamRepoCollaborator.user_id == uuid.UUID(str(event.payload["user_id"])),
        )
        .values(status=CollaboratorStatus.REMOVING.value)
    )
    repo.sync_requested_at = datetime.now(UTC)


@subscriber(
    "team.builder_changed",
    "team.approved",
    "team.rejected",
    "team.withdrawn",
    name="team-repository-sync",
)
async def team_changed(db: AsyncSession, event: DomainEvent) -> None:
    repo = await repository_of(db, uuid.UUID(str(event.payload["team_id"])))
    if repo is not None:
        repo.sync_requested_at = datetime.now(UTC)
