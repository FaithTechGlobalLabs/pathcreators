"""Reading each team's app: recent logs from its namespace and, after a failed deploy, the end
of the run's log from GitHub Actions (E10.S2.T1, HOST-05, GIT-09).

Runs in the worker (``jobs.py``), the only process with a cluster identity. Per team, strictly
inside that team:

* **Logs** come from ``TeamLogReader`` for the team's own namespace (``team_environments``),
  read as the namespace's ``deploy`` ServiceAccount, so Kubernetes refuses anything outside it
  (``integrations/kubernetes/logs.py``). Pod names and states, and the last lines per
  container: no Secrets, env values or specs.
* **Build output** is fetched only for the team's own latest deploy, and only when it failed:
  the run is the one recorded by the deploy-status callback (``deployments``, ADR-014, its
  repository taken from GitHub's signed claims), in the repository registered to this team.
  It is kept once the failed job is ``completed`` with a non-empty log (a finished run's log
  doesn't change); until then it stays "pending", for at most ``BUILD_PENDING_SECONDS``.
  GitHub errors back off per deploy (30 s doubling to 15 minutes); a missing App permission
  pauses every fetch for an hour and says so.
* Everything is cleaned, scrubbed (patterns, plus the team database's password and URL read
  from its ``team-db`` Secret, used only for this and never stored) and bounded
  (``redact.py``) before it is stored (``snapshots.py``). If that Secret can't be read, the
  round's logs are skipped rather than stored with only the patterns.
* Each team has a deadline (``team_context_team_deadline_seconds``); the log reads run on the
  reader's own threads; the order of teams rotates every round, so all are reached even when
  a round is cut short.
"""

from __future__ import annotations

import asyncio
import base64
import re
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.deployments.models import Deployment, DeployStatus
from pathcreators.integrations.github import (
    GitHubClient,
    GitHubError,
    PermissionMissingError,
    WorkflowJob,
)
from pathcreators.integrations.kubernetes import KubernetesApi, KubernetesError, ObjectRef
from pathcreators.integrations.kubernetes.logs import TeamLogReader
from pathcreators.integrations.kubernetes.team_namespace import DB_SECRET_NAME
from pathcreators.orchestrator.state.machine import EnvState
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.team_context.redact import literal_variants, redact, whole_lines
from pathcreators.team_context.settings import TeamContextSettings
from pathcreators.team_context.snapshots import (
    BuildOutput,
    LogBlock,
    PodStatus,
    SnapshotStore,
    TeamSnapshot,
)
from pathcreators.team_repos.models import TeamRepository

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
COLLECTED_STATES = (EnvState.READY.value, EnvState.ACTIVE.value)
SECRET_KEYS = ("PGPASSWORD", "database_url")
"""The team-db Secret's values that are secret (the rest is host, port, names, the CA)."""
LITERALS_SECONDS = 600
_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?", re.M)

LOGS_UNREACHABLE = "PathCreators couldn't reach the cluster to read the logs just now."
LOGS_REFUSED = "PathCreators can't read this app's logs yet (its space is still being set up)."
LOGS_UNCHECKED = (
    "PathCreators couldn't check this app's logs for passwords just now, so they aren't shown. "
    "Try again in a minute."
)
BUILD_UNAVAILABLE = "PathCreators couldn't fetch the deploy's log from GitHub just now."
BUILD_NO_PERMISSION = "PathCreators can't read build logs yet (the GitHub App lacks access)."
BUILD_NOT_AVAILABLE = "GitHub hasn't made this run's log available."
BUILD_PENDING_SECONDS = 20 * 60
"""How long a failed run's log may stay "being fetched" before the page says it isn't there."""
BUILD_BACKOFF_SECONDS = (30.0, 15 * 60.0)
PERMISSION_PAUSE_SECONDS = 3600.0


@dataclass(frozen=True)
class TeamTarget:
    team_id: uuid.UUID
    namespace: str


def failure_window(text: str) -> str:
    """The part of an Actions log that explains a failure: GitHub's line timestamps dropped,
    and the lines after the last ``##[error]`` (the reporting and clean-up steps) mostly cut."""
    text = _TIMESTAMP.sub("", text)
    lines = text.split("\n")
    errors = [i for i, line in enumerate(lines) if "##[error]" in line]
    if errors:
        lines = lines[: errors[-1] + 4]
    return "\n".join(lines)


@dataclass
class _BuildAttempts:
    """What the collector knows about fetching one failed deploy's log (in memory)."""

    first_seen: float
    failures: int = 0
    next_try: float = 0.0
    error: str | None = None
    given_up: bool = False


class Collector:
    def __init__(
        self,
        *,
        sessions: SessionFactory,
        kubernetes: KubernetesApi,
        logs: TeamLogReader,
        github: GitHubClient,
        store: SnapshotStore,
        settings: TeamContextSettings | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.sessions = sessions
        self.kubernetes = kubernetes
        self.logs = logs
        self.github = github
        self.store = store
        self.settings = settings or TeamContextSettings()
        self.clock = clock
        self.monotonic = monotonic
        self._literals: dict[str, tuple[list[str], float]] = {}
        self._builds: dict[uuid.UUID, _BuildAttempts] = {}
        self._permission_until = 0.0
        self._round = 0

    async def targets(self) -> list[TeamTarget]:
        """Every ready team, in an order that rotates each round."""
        async with self.sessions() as db:
            rows = await db.execute(
                select(TeamEnvironment.team_id, TeamEnvironment.namespace)
                .where(TeamEnvironment.state.in_(COLLECTED_STATES))
                .order_by(TeamEnvironment.team_id)
            )
            found = [TeamTarget(team_id, namespace) for team_id, namespace in rows.all()]
        if found:
            start = self._round % len(found)
            found = found[start:] + found[:start]
        self._round += 1
        return found

    async def collect_all(self) -> int:
        """Read every team with a ready environment, a few at a time. Returns how many."""
        targets = await self.targets()
        gate = asyncio.Semaphore(self.settings.team_context_concurrency)
        limit = self.settings.team_context_team_deadline_seconds

        async def one(target: TeamTarget) -> None:
            async with gate:
                try:
                    await asyncio.wait_for(self.collect(target), timeout=limit + 10)
                except Exception as exc:  # one team's trouble never stops the others
                    log.error(
                        "team_context.collect_failed",
                        team_id=str(target.team_id),
                        error=type(exc).__name__,
                    )

        await asyncio.gather(*(one(t) for t in targets))
        self._forget_old_builds()
        return len(targets)

    async def collect(self, target: TeamTarget) -> TeamSnapshot:
        deadline = self.monotonic() + self.settings.team_context_team_deadline_seconds
        previous = await self.store.get(target.team_id)
        literals = await self._team_literals(target.namespace)
        snapshot = TeamSnapshot(team_id=target.team_id, collected_at=self.clock())
        if literals is None:
            snapshot.logs_error = LOGS_UNCHECKED
        else:
            await self._read_logs(target, snapshot, literals, deadline)
        await self._read_build(target, snapshot, literals or [], previous)
        await self.store.put(snapshot, self.settings.team_context_snapshot_ttl_seconds)
        return snapshot

    # --- logs ---------------------------------------------------------------------------

    async def _team_literals(self, namespace: str) -> list[str] | None:
        """The team database's password and URL, to remove from logs; ``[]`` when the team has
        no such Secret yet, ``None`` when it couldn't be read (then nothing is shown)."""
        cached = self._literals.get(namespace)
        if cached is not None and cached[1] > self.monotonic():
            return cached[0]
        try:
            secret = await self.kubernetes.get(ObjectRef("v1", "Secret", DB_SECRET_NAME, namespace))
        except KubernetesError:
            return None
        data = (secret or {}).get("data") or {}
        found = literal_variants(
            base64.b64decode(data[key]).decode(errors="ignore")
            for key in SECRET_KEYS
            if data.get(key)
        )
        self._literals[namespace] = (found, self.monotonic() + LITERALS_SECONDS)
        return found

    async def _read_logs(
        self,
        target: TeamTarget,
        snapshot: TeamSnapshot,
        literals: list[str],
        deadline: float | None = None,
    ) -> None:
        s = self.settings
        try:
            found = await self.logs.recent_logs(
                target.namespace,
                tail_lines=s.team_context_log_lines,
                limit_bytes=s.team_context_log_bytes,
                max_pods=s.team_context_max_pods,
                deadline=deadline,
            )
        except KubernetesError as exc:
            refused = exc.status in (401, 403, 404)
            snapshot.logs_error = LOGS_REFUSED if refused else LOGS_UNREACHABLE
            snapshot.namespace_ready = exc.status not in (403, 404)
            log.warning(
                "team_context.logs_unavailable", team_id=str(target.team_id), status=exc.status
            )
            return
        snapshot.pods = [
            PodStatus(pod=p.pod, phase=p.phase, ready=p.ready, restarts=p.restarts, reason=p.reason)
            for p in found.pods
        ]
        budget = s.team_context_log_total_bytes
        blocks: list[LogBlock] = []
        # The current runs first, then crashes' previous runs, then migrations: what is
        # happening now matters most when the budget runs out.
        for c in sorted(found.logs, key=lambda c: (c.init, c.previous)):
            if budget <= 0:
                break
            cleaned = redact(
                c.text,
                literals=literals,
                max_lines=s.team_context_log_lines,
                max_bytes=min(s.team_context_log_bytes, budget),
                line_chars=s.team_context_line_chars,
            )
            snapshot.secrets_removed += cleaned.removed
            if not cleaned.text:
                continue
            budget -= len(cleaned.text.encode())
            blocks.append(
                LogBlock(
                    pod=c.pod,
                    container=c.container,
                    previous=c.previous,
                    init=c.init,
                    text=cleaned.text,
                    truncated=cleaned.truncated or c.truncated,
                )
            )
        snapshot.logs = blocks

    # --- build output -------------------------------------------------------------------

    async def _read_build(
        self,
        target: TeamTarget,
        snapshot: TeamSnapshot,
        literals: list[str],
        previous: TeamSnapshot | None,
    ) -> None:
        async with self.sessions() as db:
            latest = (
                await db.scalars(
                    select(Deployment)
                    .where(Deployment.team_id == target.team_id)
                    .order_by(Deployment.started_at.desc(), Deployment.created_at.desc())
                    .limit(1)
                )
            ).one_or_none()
            if latest is None or latest.status != DeployStatus.FAILED.value:
                return
            repo = (
                await db.scalars(
                    select(TeamRepository).where(
                        TeamRepository.team_id == target.team_id,
                        TeamRepository.github_id == latest.repository_github_id,
                    )
                )
            ).one_or_none()
        if (
            previous is not None
            and previous.build is not None
            and previous.build.deployment_id == latest.id
        ):
            snapshot.build = previous.build  # complete and non-empty when it was kept
            return
        if repo is None:
            return  # not this team's repository (or not registered yet): show nothing
        now = self.monotonic()
        if now < self._permission_until:
            snapshot.build_error = BUILD_NO_PERMISSION
            return
        state = self._builds.setdefault(latest.id, _BuildAttempts(first_seen=now))
        if state.given_up or now < state.next_try:
            snapshot.build_error = state.error
            return
        try:
            build = await self._fetch_build(repo.name, latest, literals)
        except PermissionMissingError:
            self._permission_until = now + PERMISSION_PAUSE_SECONDS
            snapshot.build_error = BUILD_NO_PERMISSION
            log.error("team_context.build_permission_missing", fix="GitHub App: Actions read")
            return
        except GitHubError as exc:
            state.failures += 1
            low, high = BUILD_BACKOFF_SECONDS
            state.next_try = now + min(low * 2 ** (state.failures - 1), high)
            state.error = snapshot.build_error = BUILD_UNAVAILABLE
            log.warning(
                "team_context.build_unavailable",
                team_id=str(target.team_id),
                error=type(exc).__name__,
                retry_in=round(state.next_try - now),
            )
            return
        if build is None:  # the run isn't finished, or its log isn't there yet
            if now - state.first_seen > BUILD_PENDING_SECONDS:
                state.given_up = True
                state.error = snapshot.build_error = BUILD_NOT_AVAILABLE
            return
        self._builds.pop(latest.id, None)
        snapshot.build = build

    def _forget_old_builds(self) -> None:
        cutoff = self.monotonic() - 24 * 3600
        for key in [k for k, v in self._builds.items() if v.first_seen < cutoff]:
            del self._builds[key]

    async def _fetch_build(
        self, repo: str, deployment: Deployment, literals: list[str]
    ) -> BuildOutput | None:
        """The end of the failed job's log, or ``None`` while it isn't complete or is empty."""
        s = self.settings
        jobs = await self.github.list_run_jobs(repo, deployment.run_id, deployment.run_attempt)
        failed: list[WorkflowJob] = [j for j in jobs if j.conclusion == "failure"] or jobs[:1]
        if not failed or failed[0].status != "completed":
            return None
        job = failed[0]
        raw = await self.github.job_log_tail(repo, job.id, s.team_context_build_download_bytes)
        if not raw.strip():
            return None
        raw = whole_lines(
            raw,
            cut_start=len(raw.encode()) >= s.team_context_build_download_bytes,
            cut_end=False,
        )
        cleaned = redact(
            failure_window(raw),
            literals=literals,
            max_lines=s.team_context_build_lines,
            max_bytes=s.team_context_build_bytes,
            line_chars=s.team_context_line_chars,
        )
        if not cleaned.text.strip():
            return None
        return BuildOutput(
            deployment_id=deployment.id,
            run_id=deployment.run_id,
            run_attempt=deployment.run_attempt,
            commit_sha=deployment.commit_sha,
            job=job.name[:100],
            failed_steps=[name[:100] for name in job.failed_steps][:10],
            text=cleaned.text,
            truncated=cleaned.truncated,
            fetched_at=self.clock(),
        )
