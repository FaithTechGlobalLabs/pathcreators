"""Membership changes reach the team repository (GIT-04, outbox subscribers).

Database only, as the outbox asks: each records what changed and asks the sync job
(``sync.teams_to_sync``, every ``team_repo_sync_interval_seconds``) to look at the team, which
then invites or removes on GitHub within the minute.

* ``team.member_left`` / ``team.member_removed``: the member's accounts are marked ``removing``
  at once, so the team page shows it and a late webhook knows it was us, and the deploy
  credential is marked for replacement (F-03): once their access is gone, the sync job
  recreates the namespace's ``deploy`` ServiceAccount and writes a fresh ``PC_KUBECONFIG``, so
  a copy they took stops working.
* ``intake.github_verified`` / ``intake.github_unverified`` (E07.S6): a member verified a GitHub
  account, or replaced their verified one. The new account is invited; the old one, unless it
  is the member's current account again, is marked ``removing``.
* ``team.approved`` / ``team.rejected`` / ``team.withdrawn``: look at the team again.

Access follows **membership**, not the builder flag (GIT-03 invites "every team member",
GIT-06 "only team members"), so ``team.builder_changed`` changes nothing here.

The worker dispatches the outbox and hosts the orchestrator (E05.S3), so the subscriber also
queues the sync job right after its commit and the change reaches GitHub in seconds rather than
at the next tick. (The same happens in the API when it hosts an orchestrator locally; with
none in the process, the tick does it.)

The sync job also compares the team's verified GitHub ids with the invitations on every run, so
a missed or failed event costs at most one interval.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import event as orm_event
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.intake.models import Intake
from pathcreators.orchestrator.framework.service import local_orchestrator
from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.team_repos.models import (
    CollaboratorStatus,
    TeamRepoCollaborator,
    TeamRepository,
)
from pathcreators.team_repos.queries import repository_of
from pathcreators.team_repos.sync import utcnow

SYNC_JOB = "team_repos.sync_members"
SYNC_LOCK = f"periodic:{SYNC_JOB}"
"""The lock and queueing lock Procrastinate gives the periodic runs of the job
(``jobs/runner.py``): an ad-hoc run shares them, so it never runs alongside a periodic one and
at most one run waits. Each team is also done under its own advisory lock."""
clock: Callable[[], datetime] = utcnow
"""Stamps ``sync_requested_at``; the sync clears a request made before its run started by the
worker's clock, so tests that simulate time set both."""
_background: set[asyncio.Task[None]] = set()


def request_sync(db: AsyncSession, repo: TeamRepository) -> None:
    """Ask the sync job to look at the team; if an orchestrator runs in this process, queue
    the job once ``db`` commits (one waiting run at most: the runner's queueing lock)."""
    repo.sync_requested_at = clock()
    orchestrator = local_orchestrator()
    if orchestrator is None:
        return
    loop = asyncio.get_running_loop()

    def queue(_session: object) -> None:
        task = loop.create_task(orchestrator.runner.defer(SYNC_JOB, lock=SYNC_LOCK))
        _background.add(task)
        task.add_done_callback(_background.discard)

    orm_event.listen(db.sync_session, "after_commit", queue, once=True)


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
    if repo.wired_at is not None:
        repo.deploy_rotation_requested_at = clock()
    request_sync(db, repo)


@subscriber(
    "intake.github_verified", "intake.github_unverified", name="team-repository-github-account"
)
async def github_account_changed(db: AsyncSession, event: DomainEvent) -> None:
    repo = await repository_of(db, uuid.UUID(str(event.payload["team_id"])))
    if repo is None:
        return
    previous = event.payload.get("previous_github_user_id")
    if previous is not None:
        # Events can be handled late: only if the member hasn't gone back to that account.
        current = (
            await db.execute(
                select(Intake.github_user_id, Intake.github_verified).where(
                    Intake.membership_id == uuid.UUID(str(event.payload["membership_id"]))
                )
            )
        ).first()
        if current is None or not current[1] or current[0] != int(previous):
            await db.execute(
                update(TeamRepoCollaborator)
                .where(
                    TeamRepoCollaborator.repository_id == repo.id,
                    TeamRepoCollaborator.github_user_id == int(previous),
                    TeamRepoCollaborator.user_id == uuid.UUID(str(event.payload["user_id"])),
                    TeamRepoCollaborator.status != CollaboratorStatus.REMOVAL_FAILED.value,
                )
                .values(status=CollaboratorStatus.REMOVING.value)
            )
    request_sync(db, repo)


@subscriber("team.approved", "team.rejected", "team.withdrawn", name="team-repository-sync")
async def team_changed(db: AsyncSession, event: DomainEvent) -> None:
    repo = await repository_of(db, uuid.UUID(str(event.payload["team_id"])))
    if repo is not None:
        request_sync(db, repo)
