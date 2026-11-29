"""The orchestrator: turns "this team is approved" into a namespace and a database, and gives
them back when a team is withdrawn or rejected before the event.

It runs only in the worker (E05.S3), which alone holds the cluster and teams-database
credentials. Requests (``service.py``) only write the desired state; the job,
``reconcile_team``, then compares it with the team's current status:

* **approved**: run each due part's reconciler, record the outcome per part, and move the
  environment along §6.2 (``machine.py``). A team-requested part (the repository) runs only
  once the team asked for it (``service.request_part``); its success makes the environment
  ``Ready``;
* **not approved** (withdrawn, rejected): tear each part down in reverse order, then delete
  the row (``Removing``). An environment past ``Ready`` is left to the close policy (E13).
* **the event is closed** (E13.S2): the environment goes to ``Closed`` and the close policy
  takes over (``close.py``): never provisioned again; repository, app and database follow
  D-10. A removal under way at the close finishes, even if the team is approved again.

Rules for every part, both ways:

* the attempt is counted *before* the step runs, so a process that dies mid-step still uses
  one up; after ``orchestrator_max_attempts`` the part is ``failed``, the environment is
  ``Failed`` (provisioning), ``pathcreators_provisioning_failures_total`` goes up (alert
  ``PathCreatorsProvisioningFailed``, OPS-04) and the audit log says so (PROV-02);
* between attempts: exponential backoff with jitter;
* every team is its own job and holds its own advisory lock (the console actions and the size
  check take the same lock), so one team never holds up another (PROV-04);
* a part waits while a part it depends on hasn't succeeded;
* a periodic sweep re-queues anything due, so a lost job or a restart costs one interval.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import and_, exists, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.gateway.window.models import AccessClosure
from pathcreators.observability.catalog import provisioning_metrics
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.close import (
    DUE_STATES as CLOSE_DUE_STATES,
)
from pathcreators.orchestrator.framework.close import (
    ClosePolicyRunner,
    CloseStepRunner,
    current_closure,
)
from pathcreators.orchestrator.framework.reconciler import (
    EnvironmentSpec,
    PartResult,
    PeriodicJob,
    ReconcileContext,
    ReconcileError,
    Reconciler,
    is_requested,
    order_reconcilers,
)
from pathcreators.orchestrator.framework.runner import JobRunner
from pathcreators.orchestrator.framework.service import (
    SYSTEM,
    EnvironmentRequestError,
    lock_key,
    move,
    new_part,
    requeue,
)
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.state.machine import (
    CLOSABLE_STATES,
    CLOSED_STATES,
    PROVISIONED_STATES,
    REMOVABLE_STATES,
    EnvState,
    PartState,
    path_to,
    summarise,
)
from pathcreators.orchestrator.state.models import (
    ERROR_MAX_LENGTH,
    TeamClose,
    TeamCloseStep,
    TeamEnvironment,
    TeamEnvironmentPart,
)
from pathcreators.team_repos.models import TeamRepository

log = structlog.get_logger(__name__)

RECONCILE_JOB = "orchestrator.reconcile_team"
SWEEP_JOB = "orchestrator.sweep"
DUE_STATES = (PartState.PENDING.value, PartState.RETRYING.value, PartState.IN_PROGRESS.value)
POST_EVENT = frozenset({EnvState.ACTIVE, EnvState.CLOSED, EnvState.ARCHIVED})


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Backoff:
    base: float
    maximum: float
    jitter: float = 0.2

    def delay(self, failed_attempts: int) -> float:
        raw = min(self.maximum, self.base * 2.0 ** max(0, failed_attempts - 1))
        spread = raw * self.jitter
        return max(0.0, raw + random.uniform(-spread, spread))  # noqa: S311  (not security)


def _short(message: str) -> str:
    return message if len(message) <= ERROR_MAX_LENGTH else message[: ERROR_MAX_LENGTH - 1] + "…"


def _ids(rows: Sequence[uuid.UUID | None]) -> set[uuid.UUID]:
    return {r for r in rows if r is not None}


def teardown_step(part: str) -> str:
    return f"{part}_teardown"


class Orchestrator:
    def __init__(
        self,
        database: Database,
        runner: JobRunner,
        reconcilers: Sequence[Reconciler],
        settings: OrchestratorSettings,
        *,
        clock: Callable[[], datetime] = utcnow,
        close_steps: Sequence[CloseStepRunner] = (),
        close_policy: ClosePolicySettings | None = None,
        provisioning_lead: timedelta | None = None,
    ) -> None:
        self.database = database
        self.runner = runner
        self.reconcilers = order_reconcilers(reconcilers)
        self.by_part = {r.part: r for r in self.reconcilers}
        self.requested_parts = frozenset(r.part for r in self.reconcilers if is_requested(r))
        self.settings = settings
        self.clock = clock
        self.backoff = Backoff(
            settings.orchestrator_backoff_base_seconds, settings.orchestrator_backoff_max_seconds
        )
        self.metrics = provisioning_metrics()
        self.metrics.declare_steps(*self.by_part, *(teardown_step(p) for p in self.by_part))
        self.close_policy = close_policy or ClosePolicySettings()
        self.provisioning_lead = (
            provisioning_lead if provisioning_lead is not None else service.provisioning_lead()
        )
        """E13.S3's ``spend_provisioning_lead_hours``: approved teams wait for it."""
        self.closer = ClosePolicyRunner(self, close_steps, self.close_policy)

    def install(self) -> None:
        """Register the jobs with the runner (once per process)."""
        self.runner.register(RECONCILE_JOB, self._reconcile_job)
        self.runner.register(
            SWEEP_JOB, self._sweep_job, every=self.settings.orchestrator_sweep_interval_seconds
        )
        for reconciler in self.reconcilers:
            for job in getattr(reconciler, "periodic", ()):
                self.runner.register(job.name, self._periodic_handler(job), every=job.every)

    def _periodic_handler(self, job: PeriodicJob) -> Callable[[dict[str, Any]], Awaitable[None]]:
        async def handler(payload: dict[str, Any]) -> None:
            await job.run(self)

        return handler

    @property
    def parts(self) -> list[str]:
        """The parts provisioned on approval (team-requested ones are left out)."""
        return [r.part for r in self.reconcilers if r.part not in self.requested_parts]

    # --- requests: thin wrappers over service.py with this orchestrator's parts -----------

    async def ensure_environment(
        self, session: AsyncSession, team_id: uuid.UUID, *, actor: audit.Actor = SYSTEM
    ) -> TeamEnvironment | None:
        return await service.ensure_environment(
            session, team_id, settings=self.settings, actor=actor, parts=self.parts
        )

    async def request_provisioning(
        self, session: AsyncSession, team_id: uuid.UUID, *, actor: audit.Actor = SYSTEM
    ) -> TeamEnvironment:
        if await session.get(Team, team_id) is None:
            raise EnvironmentRequestError("not_found", "We can't find that team.", 404)
        env = await self.ensure_environment(session, team_id, actor=actor)
        if env is None:
            await session.rollback()
            raise EnvironmentRequestError(
                "team_not_approved", "Only approved teams get a hosting space and a database."
            )
        await session.commit()
        await self._queue_unless_hooked(team_id)
        return env

    async def retry(
        self,
        session: AsyncSession,
        team_id: uuid.UUID,
        *,
        actor: audit.Actor,
        part: str | None = None,
    ) -> TeamEnvironment:
        env = await service.retry(session, team_id, actor=actor, part=part)
        await self._queue_unless_hooked(team_id)
        return env

    async def reprovision(
        self, session: AsyncSession, team_id: uuid.UUID, part: str, *, actor: audit.Actor
    ) -> TeamEnvironment:
        if part not in self.by_part:
            raise EnvironmentRequestError("unknown_part", f"There is no part called {part!r}.", 404)
        env = await service.reprovision(session, team_id, part, actor=actor)
        await self._queue_unless_hooked(team_id)
        return env

    async def _queue_unless_hooked(self, team_id: uuid.UUID) -> None:
        # As this process's local orchestrator, service.py already queued it after commit.
        if service.local_orchestrator() is not self:
            await self.queue(team_id)

    # --- jobs ---------------------------------------------------------------------------

    async def queue(self, team_id: uuid.UUID, *, run_at: datetime | None = None) -> None:
        await self.runner.defer(
            RECONCILE_JOB, {"team_id": str(team_id)}, lock=f"team-env:{team_id}", run_at=run_at
        )

    async def _reconcile_job(self, payload: dict[str, Any]) -> None:
        await self.reconcile_team(uuid.UUID(str(payload["team_id"])))

    async def _sweep_job(self, payload: dict[str, Any]) -> None:
        await self.sweep()

    async def sweep(self) -> list[uuid.UUID]:
        """Queue every team with work due: a part due now (for an approved environment, once
        the provisioning lead time has come), a removal (the team isn't approved any more), a
        maintenance request, or close-policy work. By default also create environments
        for approved teams that have none. Returns the teams queued."""
        now = self.clock()
        closed_event = exists().where(
            AccessClosure.event_id == Event.id,
            AccessClosure.window_closes_at == Event.window_closes_at,
        )
        async with self.database.session() as session:
            if self.settings.orchestrator_provision_approved_teams:
                missing = (
                    await session.scalars(
                        select(Team.id)
                        .join(Event, Event.id == Team.event_id)
                        .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
                        .where(Team.status == TeamStatus.APPROVED.value)
                        .where(TeamEnvironment.id.is_(None))
                        .where(~closed_event)  # a closed event is never provisioned again
                    )
                ).all()
                for team_id in missing:
                    await self.ensure_environment(session, team_id)
                    await session.commit()
            lead = self.provisioning_lead
            due = set(
                (
                    await session.scalars(
                        select(TeamEnvironment.team_id)
                        .join(TeamEnvironmentPart)
                        .join(Event, Event.id == TeamEnvironment.event_id)
                        .where(TeamEnvironmentPart.state.in_(DUE_STATES))
                        .where(  # an approved team waits for the provisioning lead time
                            or_(
                                TeamEnvironment.state != EnvState.APPROVED.value,
                                Event.window_opens_at <= now + lead,
                            )
                        )
                        .where(
                            or_(
                                TeamEnvironmentPart.next_attempt_at.is_(None),
                                TeamEnvironmentPart.next_attempt_at <= now,
                            )
                        )
                    )
                ).all()
            )
            due |= set(
                (
                    await session.scalars(
                        select(TeamEnvironment.team_id)
                        .join(Team, Team.id == TeamEnvironment.team_id)
                        .where(Team.status != TeamStatus.APPROVED.value)
                        .where(TeamEnvironment.state.in_([s.value for s in REMOVABLE_STATES]))
                    )
                ).all()
            )
            due |= set(
                (
                    await session.scalars(
                        select(TeamEnvironment.team_id).where(
                            TeamEnvironment.database_maintenance_action.is_not(None)
                        )
                    )
                ).all()
            )
            due |= await self._close_due(session, now, closed_event)
        await self.closer.clean_orphans()
        for team_id in sorted(due):
            await self.queue(team_id)
        return sorted(due)

    async def _close_due(
        self, session: AsyncSession, now: datetime, closed_event: Any
    ) -> set[uuid.UUID]:
        """Teams the close policy has work for (E13.S2): an environment of a closed event that
        isn't closed yet (or a closed one whose close isn't recorded), a repository on GitHub
        of a closed event's team without an environment or a close, a step due now, or a close
        without steps while the policy is on (it was turned on later)."""
        due: set[uuid.UUID] = set()
        no_close = ~exists().where(TeamClose.team_id == Team.id)
        due |= set(
            (
                await session.scalars(
                    select(TeamEnvironment.team_id)
                    .join(Team, Team.id == TeamEnvironment.team_id)
                    .join(Event, Event.id == TeamEnvironment.event_id)
                    .where(closed_event)
                    .where(
                        or_(
                            TeamEnvironment.state.in_([s.value for s in CLOSABLE_STATES]),
                            and_(
                                TeamEnvironment.state.in_([s.value for s in CLOSED_STATES]),
                                no_close,
                            ),
                        )
                    )
                )
            ).all()
        )
        due |= set(
            (
                await session.scalars(
                    select(Team.id)
                    .join(Event, Event.id == Team.event_id)
                    .join(TeamRepository, TeamRepository.team_id == Team.id)
                    .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
                    .where(closed_event)
                    .where(TeamRepository.github_id.is_not(None))
                    .where(TeamEnvironment.id.is_(None))
                    .where(no_close)
                )
            ).all()
        )
        due |= _ids(
            (
                await session.scalars(
                    select(TeamClose.team_id)
                    .where(TeamClose.team_id.is_not(None))
                    .join(TeamCloseStep, TeamCloseStep.close_id == TeamClose.id)
                    .where(TeamCloseStep.state.in_(CLOSE_DUE_STATES))
                    .where(TeamCloseStep.due_at <= now)
                    .where(
                        or_(
                            TeamCloseStep.next_attempt_at.is_(None),
                            TeamCloseStep.next_attempt_at <= now,
                        )
                    )
                )
            ).all()
        )
        if self.close_policy.close_policy_enabled:
            due |= _ids(
                (
                    await session.scalars(
                        select(TeamClose.team_id)
                        .where(TeamClose.team_id.is_not(None))
                        .where(~exists().where(TeamCloseStep.close_id == TeamClose.id))
                    )
                ).all()
            )
        # A reopened event (AI access extended after the cut-off): give back the repositories
        # the close archived.
        due |= _ids(
            (
                await session.scalars(
                    select(TeamClose.team_id)
                    .join(Event, Event.id == TeamClose.event_id)
                    .where(TeamClose.repo_archived_by_close.is_(True))
                    .where(TeamClose.transferred_at.is_(None))
                    .where(~closed_event)
                )
            ).all()
        )
        return due

    @asynccontextmanager
    async def team_lock(self, team_id: uuid.UUID) -> AsyncIterator[bool]:
        """The team's advisory lock without waiting: yields whether it was taken."""
        async with self.database.engine.connect() as conn:
            got = bool(
                (
                    await conn.execute(
                        text("SELECT pg_try_advisory_lock(:k)"), {"k": lock_key(team_id)}
                    )
                ).scalar()
            )
            await conn.commit()
            try:
                yield got
            finally:
                if got:
                    await conn.execute(
                        text("SELECT pg_advisory_unlock(:k)"), {"k": lock_key(team_id)}
                    )
                    await conn.commit()

    async def reconcile_team(self, team_id: uuid.UUID) -> None:
        """Do whatever one team's environment needs now (the job). Safe to call any time,
        from any number of processes: the team's advisory lock lets one run at a time."""
        async with self.team_lock(team_id) as got:
            if not got:
                log.info("orchestrator.busy", team_id=str(team_id))
                return
            await self._reconcile_locked(team_id)

    async def _reconcile_locked(self, team_id: uuid.UUID) -> None:
        async with self.database.session() as session:
            env = await service.environment_of(session, team_id)
            if env is None:
                await self._close_without_environment(session, team_id)
                return
            team = await session.get(Team, team_id, populate_existing=True)
            event = await session.get(Event, env.event_id, populate_existing=True)
            assert team is not None  # noqa: S101  (FK, RESTRICT)
            assert event is not None  # noqa: S101
            spec = EnvironmentSpec(
                environment_id=env.id,
                team_id=env.team_id,
                event_id=env.event_id,
                team_name=team.name,
                event_name=event.name,
                namespace=env.namespace,
                database_name=env.database_name,
                database_size_limit_mb=env.database_size_limit_mb,
                database_size_state=env.database_size_state,
            )
            parts = await service.parts_of(session, env.id)

            state = EnvState(env.state)
            closure = await current_closure(session, event)
            if state in CLOSED_STATES or (closure is not None and state in CLOSABLE_STATES):
                await self.closer.run(
                    session, team_id=team_id, event=event, env=env, spec=spec, parts=parts
                )
                return
            if closure is not None and state is EnvState.REMOVING:
                # A closed event gets nothing new: the removal finishes even if the team was
                # approved again meanwhile.
                await self._remove(session, env, parts, spec, team.status)
                return

            if team.status != TeamStatus.APPROVED.value:
                await self._remove(session, env, parts, spec, team.status)
                return

            if env.state == EnvState.REMOVING.value:  # approved again mid-removal
                move(env, EnvState.APPROVED)
                for row in parts.values():
                    requeue(row)
                await self._audit(session, env, "team_environment.removal_cancelled")
            for reconciler in self.reconcilers:
                if reconciler.part not in parts and reconciler.part not in self.requested_parts:
                    parts[reconciler.part] = new_part(env, reconciler.part)
                    session.add(parts[reconciler.part])
            await session.commit()

            waiting_until = service.scheduled_for(env, event, self.provisioning_lead, self.clock())
            if waiting_until is not None:
                # Approved early: the request is recorded; provisioning starts at the lead time.
                log.info(
                    "orchestrator.provisioning_scheduled",
                    team_id=str(team_id),
                    at=waiting_until.isoformat(),
                )
                await self.queue(team_id, run_at=waiting_until)
                return

            for reconciler in self.reconcilers:
                found = parts.get(reconciler.part)
                if found is None or not self._due(found):
                    continue  # a team-requested part nobody asked for yet, or not due
                row = found
                if any(
                    d not in parts or parts[d].state != PartState.SUCCEEDED.value
                    for d in reconciler.depends_on
                ):
                    continue
                if env.state == EnvState.APPROVED.value:
                    move(env, EnvState.PROVISIONING)
                    await self._audit(session, env, "team_environment.provisioning_started")
                await self._attempt(session, env, row, reconciler, spec, parts, teardown=False)

            await self._settle(session, env, parts)
            await self._maintain(session, env, parts)

    async def _close_without_environment(self, session: AsyncSession, team_id: uuid.UUID) -> None:
        """A team with no environment (withdrawn before the close, or never provisioned) whose
        repository is on GitHub: the close policy archives it (E13.S2)."""
        close_exists = await session.scalar(
            select(TeamClose.id).where(TeamClose.team_id == team_id)
        )
        if close_exists is None:
            has_repo = await session.scalar(
                select(TeamRepository.id).where(
                    TeamRepository.team_id == team_id, TeamRepository.github_id.is_not(None)
                )
            )
            if has_repo is None:
                return
        team = await session.get(Team, team_id)
        if team is None:
            return
        event = await session.get(Event, team.event_id, populate_existing=True)
        assert event is not None  # noqa: S101
        await self.closer.run(session, team_id=team_id, event=event, env=None, spec=None, parts={})

    # --- one attempt at one part ----------------------------------------------------------

    async def _attempt(
        self,
        session: AsyncSession,
        env: TeamEnvironment,
        row: TeamEnvironmentPart,
        reconciler: Reconciler,
        spec: EnvironmentSpec,
        parts: dict[str, TeamEnvironmentPart],
        *,
        teardown: bool,
    ) -> bool:
        """Count the attempt, commit, run the step, record the outcome. True on success."""
        step = teardown_step(row.part) if teardown else row.part
        max_attempts = self.settings.orchestrator_max_attempts
        reprovision = bool(row.details.get("reprovision_requested"))
        if row.attempts >= max_attempts:  # a crashed step that already used every attempt
            await self._give_up(
                session, env, row, step, row.last_error or "The step never finished."
            )
            return False
        row.attempts += 1
        row.state = PartState.IN_PROGRESS.value
        row.last_attempt_at = self.clock()
        await session.commit()

        ctx = ReconcileContext(
            spec=spec,
            attempt=row.attempts,
            reprovision=reprovision,
            parts={k: PartState(v.state) for k, v in parts.items()},
            details=dict(row.details or {}),
            database=self.database,
        )
        log_ = log.bind(team_id=str(env.team_id), step=step, attempt=ctx.attempt)
        error: ReconcileError | None = None
        result: PartResult | None = None
        try:
            async with asyncio.timeout(self.settings.orchestrator_step_timeout_seconds):
                if teardown:
                    await reconciler.teardown(ctx)
                else:
                    result = await reconciler.reconcile(ctx)
        except ReconcileError as exc:
            error = exc
        except TimeoutError:
            error = ReconcileError(
                f"This step took longer than {self.settings.orchestrator_step_timeout_seconds:.0f}"
                " seconds and was stopped."
            )
        except Exception as exc:
            log_.exception("orchestrator.part_crashed", error=type(exc).__name__)
            error = ReconcileError(
                f"Unexpected error ({type(exc).__name__}). Details are in the logs."
            )

        if error is None:
            self.metrics.runs.labels(step=step, outcome="succeeded").inc()
            log_.info("orchestrator.part_succeeded")
            if teardown:
                await session.delete(row)
                parts.pop(row.part, None)
            else:
                assert result is not None  # noqa: S101
                row.state = PartState.SUCCEEDED.value
                row.attempts = 0
                row.next_attempt_at = None
                row.last_error = None
                row.succeeded_at = self.clock()
                row.details = dict(result.details)
                if result.db_secret_ref is not None:
                    env.db_secret_ref = result.db_secret_ref
            await session.commit()
            return True

        row.last_error = _short(error.message)
        if not error.retryable or row.attempts >= max_attempts:
            await self._give_up(session, env, row, step, row.last_error)
            return False
        row.state = PartState.RETRYING.value
        row.next_attempt_at = self.clock() + timedelta(seconds=self.backoff.delay(row.attempts))
        self.metrics.runs.labels(step=step, outcome="retried").inc()
        log_.warning(
            "orchestrator.part_retrying",
            error=row.last_error,
            next_attempt_at=row.next_attempt_at.isoformat(),
        )
        await session.commit()
        return False

    async def _give_up(
        self,
        session: AsyncSession,
        env: TeamEnvironment,
        row: TeamEnvironmentPart,
        step: str,
        message: str,
    ) -> None:
        row.state = PartState.FAILED.value
        row.next_attempt_at = None
        row.last_error = _short(message)
        if row.details.get("teardown"):
            row.details = {**row.details, "teardown_failed": True}
        self.metrics.runs.labels(step=step, outcome="failed").inc()
        self.metrics.failures.labels(step=step).inc()
        log.error("orchestrator.part_failed", team_id=str(env.team_id), step=step, error=message)
        await self._audit(
            session,
            env,
            "team_environment.part_failed",
            {"part": row.part, "step": step, "attempts": row.attempts, "error": row.last_error},
        )
        await session.commit()

    # --- provisioning outcome -------------------------------------------------------------

    async def _settle(
        self, session: AsyncSession, env: TeamEnvironment, parts: dict[str, TeamEnvironmentPart]
    ) -> None:
        states = {k: PartState(v.state) for k, v in parts.items()}
        current = EnvState(env.state)
        target = summarise(current, states, self.requested_parts)
        failed = [p for p in parts.values() if p.state == PartState.FAILED.value]
        env.last_error = failed[0].last_error if failed else None
        if target != current:
            for step in path_to(current, target):
                move(env, step)
            action = {
                EnvState.AWAITING_REPO: "team_environment.provisioned",
                EnvState.READY: "team_environment.ready",
                EnvState.FAILED: "team_environment.failed",
            }.get(target)
            if action is not None:
                await self._audit(
                    session, env, action, {"parts": {k: v.value for k, v in states.items()}}
                )
            log.info("orchestrator.environment_state", team_id=str(env.team_id), state=target.value)
        await session.commit()
        await self._queue_next(env.team_id, parts)

    async def _queue_next(self, team_id: uuid.UUID, parts: dict[str, TeamEnvironmentPart]) -> None:
        later = [
            p.next_attempt_at
            for p in parts.values()
            if p.state == PartState.RETRYING.value and p.next_attempt_at is not None
        ]
        if later:
            await self.queue(team_id, run_at=min(later))

    # --- removal (withdrawn or rejected before the event) --------------------------------

    async def _remove(
        self,
        session: AsyncSession,
        env: TeamEnvironment,
        parts: dict[str, TeamEnvironmentPart],
        spec: EnvironmentSpec,
        team_status: str,
    ) -> None:
        state = EnvState(env.state)
        if state in POST_EVENT:
            log.warning("orchestrator.removal_after_event_start", team_id=str(env.team_id))
            return
        if state != EnvState.REMOVING:
            move(env, EnvState.REMOVING)
            for row in parts.values():
                requeue(row)
                row.details = {**row.details, "teardown": True}
            env.last_error = None
            env.database_maintenance_action = None
            await self._audit(
                session, env, "team_environment.removal_started", {"team_status": team_status}
            )
            await session.commit()

        for reconciler in reversed(self.reconcilers):
            found = parts.get(reconciler.part)
            if found is None or not self._teardown_due(found):
                continue
            if any(p in parts for p in self._dependents(reconciler.part)):
                continue  # what depends on it goes first
            if not found.details.get("teardown"):
                requeue(found)
                found.details = {**found.details, "teardown": True}
            await self._attempt(session, env, found, reconciler, spec, parts, teardown=True)

        failed = [p for p in parts.values() if p.state == PartState.FAILED.value]
        env.last_error = failed[0].last_error if failed else None
        if parts:
            await session.commit()
            await self._queue_next(env.team_id, parts)
            return
        await self._audit(
            session,
            env,
            "team_environment.removed",
            {"namespace": env.namespace, "database": env.database_name},
        )
        await session.delete(env)
        await session.commit()
        log.info("orchestrator.environment_removed", team_id=str(env.team_id))

    def _dependents(self, part: str) -> list[str]:
        return [r.part for r in self.reconcilers if part in r.depends_on]

    def _teardown_due(self, row: TeamEnvironmentPart) -> bool:
        if row.state == PartState.FAILED.value and row.details.get("teardown_failed"):
            return False
        if row.state == PartState.RETRYING.value and row.details.get("teardown"):
            return row.next_attempt_at is None or row.next_attempt_at <= self.clock()
        return True

    # --- database maintenance (the console's requests) -----------------------------------

    async def _maintain(
        self, session: AsyncSession, env: TeamEnvironment, parts: dict[str, TeamEnvironmentPart]
    ) -> None:
        action = env.database_maintenance_action
        reconciler = self.by_part.get("database")
        maintain = getattr(reconciler, "maintain", None)
        if action is None or maintain is None:
            return
        database = parts.get("database")
        error: str | None = None
        if database is None or database.state != PartState.SUCCEEDED.value:
            error = "The team's database isn't set up yet."
        else:
            try:
                await maintain(env, action, self.clock())
            except ReconcileError as exc:
                error = exc.message
        env.database_maintenance_action = None
        env.database_maintenance_requested_at = None
        env.database_maintenance_error = error
        await self._audit(
            session,
            env,
            "team_environment.database_maintenance",
            {
                "action": action,
                "outcome": "failed" if error else "done",
                "size_state": env.database_size_state,
                "size_bytes": env.database_size_bytes,
                **({"error": error} if error else {}),
            },
        )
        await session.commit()

    # --- helpers ------------------------------------------------------------------------

    def _due(self, row: TeamEnvironmentPart) -> bool:
        if row.state not in DUE_STATES:
            return False
        return row.next_attempt_at is None or row.next_attempt_at <= self.clock()

    async def _audit(
        self,
        session: AsyncSession,
        env: TeamEnvironment,
        action: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        await audit.record(
            session,
            actor=SYSTEM,
            action=action,
            target_type="team_environment",
            target_id=env.id,
            event_id=env.event_id,
            team_id=env.team_id,
            details=details,
        )


__all__ = [
    "PROVISIONED_STATES",
    "RECONCILE_JOB",
    "SWEEP_JOB",
    "Backoff",
    "EnvironmentRequestError",
    "Orchestrator",
]
