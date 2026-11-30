"""Reconciler for the ``repository`` part (E07.S2: GIT-01 … GIT-05, D-14, ADR-004).

A **team-requested** part: it runs once the leader clicks **Create repository**
(``team_repos.service.request_creation``), which moves the environment from ``AwaitingRepo``
to ``CreatingRepo``. ``reconcile`` creates the repository from the template in the org,
private, writes the deploy wiring and invites every member with a verified GitHub id; on
success the environment is ``Ready``. It is idempotent: a retry finds the repository it made,
re-uses the wiring, and invites only who isn't invited yet. ``teardown`` (a team withdrawn or
rejected before the event) removes every collaborator and invitation; the repository stays.

Two periodic jobs keep the repository in step afterwards (``team_repos.sync``):

* ``team_repos.sync_members`` (``team_repo_sync_interval_seconds``, 60 s): invite members
  whose username was verified later, remove those who left (GIT-02, GIT-04), then replace the
  deploy credential they could have copied (F-03);
* ``team_repos.poll_invitations`` (``team_repo_poll_interval_seconds``, 15 min): re-check open
  invitations in case a webhook was missed (GIT-05, ADR-004);
* ``team_repos.renew_credentials`` (``team_repo_credential_check_interval_seconds``, 10 min):
  re-issue ``PC_KUBECONFIG`` before it expires and refresh the namespace's ``ghcr-pull``
  Secret, while the team is Ready or Active, until the event's end plus a grace period.

Pacing: one GitHub client per worker process, so one mutation pacer per installation (the
builds org has one). A creation is about 15 mutations a second apart; with
``orchestrator_concurrency`` teams at a time (4) a step waits at most about a minute for the
pacer, well inside ``orchestrator_step_timeout_seconds`` (300). Teams beyond that wait in the
job queue, not in a step, so 50 clicks at once queue rather than time out.

Each team runs under the orchestrator's per-team lock; a busy or failing team is skipped.
"""

from __future__ import annotations

from typing import Any

import structlog

from pathcreators.integrations.github import GitHubSettings, build_github_client
from pathcreators.integrations.kubernetes import KubernetesApi
from pathcreators.orchestrator.framework import (
    PartResult,
    PeriodicJob,
    ReconcileContext,
    ReconcileError,
    register,
)
from pathcreators.settings import Settings, get_settings
from pathcreators.team_repos.settings import TeamRepoSettings
from pathcreators.team_repos.sync import (
    RepositoryWorker,
    for_each_team,
    teams_to_poll,
    teams_to_renew,
    teams_to_sync,
)

log = structlog.get_logger(__name__)

NOT_SET_UP = (
    "The GitHub App isn't set up on this server yet, so repositories can't be created. A "
    "FaithTech admin needs to finish the GitHub go-live steps."
)


class RepositoryReconciler:
    part = "repository"
    title = "Repository"
    depends_on: tuple[str, ...] = ("namespace", "database")
    requested = True

    def __init__(
        self,
        worker: RepositoryWorker | None = None,
        settings: TeamRepoSettings | None = None,
        kubernetes: KubernetesApi | None = None,
    ) -> None:
        self.settings = settings or get_settings(TeamRepoSettings)
        self._worker = worker
        self._kubernetes = kubernetes
        self.periodic = (
            PeriodicJob(
                "team_repos.sync_members",
                self.settings.team_repo_sync_interval_seconds,
                self.sync_job,
            ),
            PeriodicJob(
                "team_repos.poll_invitations",
                self.settings.team_repo_poll_interval_seconds,
                self.poll_job,
            ),
            PeriodicJob(
                "team_repos.renew_credentials",
                self.settings.team_repo_credential_check_interval_seconds,
                self.renew_job,
            ),
        )

    @property
    def worker(self) -> RepositoryWorker:
        if self._worker is None:
            github_settings = get_settings(GitHubSettings)
            client = build_github_client(github_settings, get_settings(Settings).environment)
            self._worker = RepositoryWorker(
                client,
                self._kubernetes,
                self.settings,
                org=github_settings.github_org or str(getattr(client, "org", "faithtech-local")),
                template=github_settings.github_template_repo,
                environments=github_settings.github_environments,
            )
            log.info(
                "team_repos.deploy_secret_mode",
                environments=github_settings.github_environments,
                where=(
                    "main-only environment"
                    if github_settings.github_environments == "required"
                    else "repository-wide"
                ),
            )
        return self._worker

    def _configured(self) -> bool:
        return self.worker.github.mode != "unconfigured"

    async def reconcile(self, ctx: ReconcileContext) -> PartResult:
        if ctx.database is None:  # pragma: no cover - the engine always passes it
            raise ReconcileError("The repository part needs the platform database.")
        if not self._configured():
            raise ReconcileError(NOT_SET_UP, retryable=False)
        details = await self.worker.create(ctx.database, ctx.spec, reprovision=ctx.reprovision)
        return PartResult(details={**details, "name": ctx.details.get("name")})

    async def teardown(self, ctx: ReconcileContext) -> None:
        if ctx.database is None or not self._configured():
            return  # nothing was ever made on GitHub
        await self.worker.remove_all(ctx.database, ctx.spec.team_id)

    async def sync_job(self, orchestrator: Any) -> None:
        if not self._configured():
            return
        database = orchestrator.database
        teams = await teams_to_sync(database)
        await for_each_team(
            teams,
            orchestrator.team_lock,
            lambda team_id: self.worker.sync_and_rotate(database, team_id),
            job="team_repos.sync_members",
        )

    async def renew_job(self, orchestrator: Any) -> None:
        if self._configured():
            await _renew(self, orchestrator)

    async def poll_job(self, orchestrator: Any) -> None:
        if not self._configured():
            return
        database = orchestrator.database
        teams = await teams_to_poll(database)
        await for_each_team(
            teams,
            orchestrator.team_lock,
            lambda team_id: self.worker.poll(database, team_id),
            job="team_repos.poll_invitations",
        )


register(RepositoryReconciler)


async def _renew(reconciler: RepositoryReconciler, orchestrator: Any) -> None:
    database = orchestrator.database
    worker = reconciler.worker
    await for_each_team(
        await teams_to_renew(database, worker),
        orchestrator.team_lock,
        lambda team_id: worker.renew_credentials(database, team_id),
        job="team_repos.renew_credentials",
    )
