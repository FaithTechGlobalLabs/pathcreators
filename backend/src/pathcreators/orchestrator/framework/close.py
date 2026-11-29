"""The close policy engine (E13.S2: D-10, CLS-02, CLS-03, M-9): what happens to a team's
repository, app and database after its event.

**When.** The event's close is E13.S1's cut-off (``access_closures``: the AI window closed and
the builder-token grace period passed). From then on the event is *closed* for the
orchestrator: ``event.access_closed`` queues its teams (``orchestrator/subscribers.py``) and the
sweep finds any it missed. Each team's job, under the team's lock, then:

1. moves the environment to ``Closed`` (from wherever it stood, §6.2 extension): provisioning
   stops for good, and nothing re-provisions a team of a closed event (``service.py``);
2. records the close (``team_closes``: when, the app's address) and plans the steps
   (``team_close_steps``), each due at the close plus its period from ``ClosePolicySettings``
   (shared with E13.S1's reminders, so what builders are told and what happens agree):

   ================  ==================================  ================================
   step              due                                 what
   ================  ==================================  ================================
   repo_archive      at the close                        read-only in the org
   repo_transfer     when the leader asks (in the offer)  moved to the leader's account
   repo_offer_end    close + ``repo_transfer_days``      stays archived in the org
   database_dump     at the close (again once the app    a copy to download
                     is gone)
   app_remove        close + ``app_keep_days``           namespace and route deleted
   database_drop     close + ``database_keep_days``      database, role and copy deleted
   ================  ==================================  ================================

3. runs the steps that are due. When every step has succeeded (or had nothing to do), the
   environment is ``Archived``.

With ``close_policy_enabled`` off the environment still closes, but no step is planned.

**Rules for every step**, as for the provisioning parts (``engine.py``): idempotent (it is run
again after any failure); the attempt is counted before it runs; ``ReconcileError`` with words
a person can act on, ``retryable=False`` to skip the retries; exponential backoff with jitter
between attempts; after ``orchestrator_max_attempts`` the step is ``failed``,
``pathcreators_provisioning_failures_total`` goes up (step ``close_<name>``) and the audit log
says so. A step may also answer "waiting" (GitHub finishing a transfer, another step first):
not a failure, it looks again later. Every outcome is audited (``team_close.*``) and shown per
team on the team page and in the close report.

**Steps are private modules**: a class with ``step`` and ``title`` and ``async run(ctx) ->
CloseOutcome``, registered with ``register_close_step`` from a module under
``orchestrator/reconcilers/`` (``close_policy.py``), found by ``discover_close_steps``.

**Withdrawn or removed teams** (E07.S1): an environment that is ``Removing`` at the close
finishes its removal, even if the team is approved again (a closed event gets nothing new).
A team without an environment but with a repository on GitHub still gets ``repo_archive``.

**A reopened event** (a manager extends AI access after the cut-off, EVT-03): steps wait while
the window is open. At the next close the periods count again from the new close time.
"""

from __future__ import annotations

import asyncio
import importlib
import pkgutil
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.gateway.window.models import AccessClosure
from pathcreators.orchestrator.framework.reconciler import (
    RECONCILERS_PACKAGE,
    EnvironmentSpec,
    ReconcileContext,
    ReconcileError,
)
from pathcreators.orchestrator.framework.service import SYSTEM, move
from pathcreators.orchestrator.state.machine import (
    CLOSABLE_STATES,
    EnvState,
    PartState,
)
from pathcreators.orchestrator.state.models import (
    CLOSE_STEP_DONE,
    ERROR_MAX_LENGTH,
    CloseStep,
    CloseStepState,
    TeamClose,
    TeamCloseStep,
    TeamEnvironment,
    TeamEnvironmentPart,
)

if TYPE_CHECKING:
    from pathcreators.orchestrator.framework.engine import Orchestrator

log = structlog.get_logger(__name__)

ORDER: tuple[CloseStep, ...] = (
    CloseStep.REPO_ARCHIVE,
    CloseStep.REPO_TRANSFER,
    CloseStep.REPO_OFFER_END,
    CloseStep.DATABASE_DUMP,
    CloseStep.APP_REMOVE,
    CloseStep.DATABASE_DROP,
)
STEP_TITLES: dict[str, str] = {
    CloseStep.REPO_ARCHIVE: "Make the repository read-only",
    CloseStep.REPO_TRANSFER: "Move the repository to the leader",
    CloseStep.REPO_OFFER_END: "End the transfer offer",
    CloseStep.DATABASE_DUMP: "Copy the database",
    CloseStep.APP_REMOVE: "Remove the app",
    CloseStep.DATABASE_DROP: "Delete the database",
}
DUE_STATES = (
    CloseStepState.PENDING.value,
    CloseStepState.RETRYING.value,
    CloseStepState.WAITING.value,
    CloseStepState.IN_PROGRESS.value,
)
TIMED_STEPS = frozenset({CloseStep.REPO_OFFER_END, CloseStep.APP_REMOVE, CloseStep.DATABASE_DROP})
"""Steps due a period after the close: moved if a reopened event closes again."""


def metric_step(step: str) -> str:
    return f"close_{step}"


# --- the step contract ----------------------------------------------------------------------


@dataclass(frozen=True)
class CloseSnapshot:
    """The team's close as a step sees it (``team_closes``)."""

    close_id: uuid.UUID
    team_id: uuid.UUID
    event_id: uuid.UUID
    environment_id: uuid.UUID | None
    closes_at: datetime
    repo_github_id: int | None = None
    repo_full_name: str | None = None
    repo_html_url: str | None = None
    app_url: str | None = None
    transfer_to_github_id: int | None = None
    transfer_to_login: str | None = None
    transfer_requested_at: datetime | None = None
    transfer_notice_until: datetime | None = None
    transfer_asked_at: datetime | None = None
    transferred_at: datetime | None = None
    repo_archived_by_close: bool = False
    dump_key: str | None = None
    dumped_at: datetime | None = None
    dump_verified_at: datetime | None = None

    @classmethod
    def of(cls, row: TeamClose) -> CloseSnapshot:
        if row.team_id is None or row.event_id is None:  # pragma: no cover - runner never
            raise ValueError("a close whose team or event is gone has no steps to run")
        return cls(
            close_id=row.id,
            team_id=row.team_id,
            event_id=row.event_id,
            environment_id=row.environment_id,
            closes_at=row.closes_at,
            repo_github_id=row.repo_github_id,
            repo_full_name=row.repo_full_name,
            repo_html_url=row.repo_html_url,
            app_url=row.app_url,
            transfer_to_github_id=row.transfer_to_github_id,
            transfer_to_login=row.transfer_to_login,
            transfer_requested_at=row.transfer_requested_at,
            transfer_notice_until=row.transfer_notice_until,
            transfer_asked_at=row.transfer_asked_at,
            transferred_at=row.transferred_at,
            repo_archived_by_close=bool(row.repo_archived_by_close),
            dump_key=row.dump_key,
            dumped_at=row.dumped_at,
            dump_verified_at=row.dump_verified_at,
        )


@dataclass(frozen=True)
class CloseContext:
    close: CloseSnapshot
    step: str
    attempt: int
    now: datetime
    database: Database
    """The platform database. The engine's session is never shared: open your own."""
    spec: EnvironmentSpec | None
    """None for a team without an environment (withdrawn before the close)."""
    details: Mapping[str, Any] = field(default_factory=dict)
    """This step's details before the attempt."""
    steps: Mapping[str, CloseStepState] = field(default_factory=dict)
    """Every planned step's state."""
    finished: Mapping[str, datetime | None] = field(default_factory=dict)
    """When each planned step last finished (``None`` while it hasn't)."""
    parts: Mapping[str, PartState] = field(default_factory=dict)
    """The environment's parts that still exist."""
    teardown: Callable[[str], Awaitable[bool]] | None = None
    """Tear one part down with its reconciler and forget it (the app and database steps).
    False if the part doesn't exist (any more)."""


@dataclass(frozen=True)
class CloseOutcome:
    state: Literal["succeeded", "skipped", "waiting"] = "succeeded"
    details: dict[str, Any] = field(default_factory=dict)
    """Merged into the step's details (shown in the report). Never secret values."""
    updates: dict[str, Any] = field(default_factory=dict)
    """``team_closes`` columns to set (``dump_key``, ``transferred_at``...)."""
    recheck_after: float = 60.0
    """``waiting``: look again after this many seconds."""
    requeue: tuple[str, ...] = ()
    """Steps that succeeded before and should run again now (a fresh database copy once the
    app is gone)."""


class CloseStepRunner(Protocol):
    step: str
    title: str

    async def run(self, ctx: CloseContext) -> CloseOutcome: ...


_registry: list[Callable[[], CloseStepRunner]] = []


def register_close_step(factory: Callable[[], CloseStepRunner]) -> Callable[[], CloseStepRunner]:
    """Register a close step class or zero-argument factory (at import time)."""
    if factory not in _registry:
        _registry.append(factory)
    return factory


def discover_close_steps() -> list[CloseStepRunner]:
    """Import every module under ``orchestrator/reconcilers/`` and build each close step."""
    package = importlib.import_module(RECONCILERS_PACKAGE)
    for info in pkgutil.iter_modules(package.__path__, prefix=f"{RECONCILERS_PACKAGE}."):
        importlib.import_module(info.name)
    steps = [factory() for factory in _registry]
    names = [s.step for s in steps]
    if len(set(names)) != len(names):
        raise ValueError(f"two close steps share a name: {sorted(names)}")
    return steps


# --- when an event is closed ------------------------------------------------------------------


async def current_closure(session: AsyncSession, event: Event) -> AccessClosure | None:
    """The cut-off of the event's current window, if it has been applied: the event is closed.
    None while the window is open (or reopened by an extension) or the cut-off is pending."""
    return (
        await session.scalars(
            select(AccessClosure).where(
                AccessClosure.event_id == event.id,
                AccessClosure.window_closes_at == event.window_closes_at,
            )
        )
    ).one_or_none()


def plan(
    close: TeamClose, *, has_environment: bool, policy: ClosePolicySettings, now: datetime
) -> dict[CloseStep, datetime]:
    """The steps a team's close needs, and when each is due: at once, or the period after the
    event ended (the leader's transfer is added only when asked for)."""
    at = close.closes_at
    if not has_environment:
        return {CloseStep.REPO_ARCHIVE: min(at, now)}
    return {
        CloseStep.REPO_ARCHIVE: min(at, now),
        CloseStep.REPO_OFFER_END: at + timedelta(days=policy.close_policy_repo_transfer_days),
        CloseStep.DATABASE_DUMP: min(at, now),
        CloseStep.APP_REMOVE: at + timedelta(days=policy.close_policy_app_keep_days),
        CloseStep.DATABASE_DROP: at + timedelta(days=policy.close_policy_database_keep_days),
    }


def period_start(event: Event, closure: AccessClosure) -> datetime:
    """When the event ended, for the periods: its ``ends_at``, or the AI window's close if
    that came later (an extension past the planned end). The close reminders promise the
    periods "after the event"."""
    return max(event.ends_at, closure.window_closes_at)


def due_for(step: CloseStep, closes_at: datetime, policy: ClosePolicySettings) -> datetime:
    days = {
        CloseStep.REPO_OFFER_END: policy.close_policy_repo_transfer_days,
        CloseStep.APP_REMOVE: policy.close_policy_app_keep_days,
        CloseStep.DATABASE_DROP: policy.close_policy_database_keep_days,
    }.get(step, 0)
    return closes_at + timedelta(days=days)


async def close_of(session: AsyncSession, team_id: uuid.UUID) -> TeamClose | None:
    return (
        await session.scalars(
            select(TeamClose)
            .where(TeamClose.team_id == team_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()


async def steps_of(session: AsyncSession, close_id: uuid.UUID) -> dict[str, TeamCloseStep]:
    rows = (
        await session.scalars(
            select(TeamCloseStep)
            .where(TeamCloseStep.close_id == close_id)
            .execution_options(populate_existing=True)
        )
    ).all()
    return {r.step: r for r in rows}


def new_step(close: TeamClose, step: CloseStep, due_at: datetime) -> TeamCloseStep:
    return TeamCloseStep(
        close_id=close.id,
        step=step.value,
        state=CloseStepState.PENDING.value,
        due_at=due_at,
        attempts=0,
        details={},
    )


def _short(message: str) -> str:
    return message if len(message) <= ERROR_MAX_LENGTH else message[: ERROR_MAX_LENGTH - 1] + "…"


# --- the runner -------------------------------------------------------------------------------


class ClosePolicyRunner:
    """Runs the close policy for one team at a time, from the orchestrator's team job."""

    def __init__(
        self,
        orchestrator: Orchestrator,
        steps: Sequence[CloseStepRunner],
        policy: ClosePolicySettings,
    ) -> None:
        self.orchestrator = orchestrator
        self.steps = {s.step: s for s in steps}
        unknown = set(self.steps) - {s.value for s in CloseStep}
        if unknown:
            raise ValueError(f"unknown close steps: {sorted(unknown)}")
        self.policy = policy
        orchestrator.metrics.declare_steps(*(metric_step(s) for s in self.steps))

    @property
    def clock(self) -> Callable[[], datetime]:
        return self.orchestrator.clock

    # --- starting ---------------------------------------------------------------------------

    async def start(
        self,
        session: AsyncSession,
        *,
        team_id: uuid.UUID,
        event: Event,
        closure: AccessClosure,
        env: TeamEnvironment | None,
    ) -> TeamClose:
        """Close the team's environment (if it has one), record the close and plan its steps.
        Idempotent; a later closure (the event reopened and closed again) moves the periods.
        Commits."""
        if env is not None and EnvState(env.state) in CLOSABLE_STATES:
            previous = env.state
            move(env, EnvState.CLOSED)
            env.last_error = None
            env.database_maintenance_action = None
            await self._audit(
                session,
                "team_environment.closed",
                team_id=team_id,
                event_id=event.id,
                target=("team_environment", env.id),
                details={"from": previous, "closure_id": str(closure.id)},
            )
        close = await close_of(session, team_id)
        if close is None:
            try:
                async with session.begin_nested():
                    close = TeamClose(
                        id=uuid.uuid4(),
                        team_id=team_id,
                        event_id=event.id,
                        environment_id=env.id if env is not None else None,
                        closure_id=closure.id,
                        closes_at=period_start(event, closure),
                        app_url=env.app_url if env is not None else None,
                    )
                    session.add(close)
                    await session.flush()
            except IntegrityError:  # pragma: no cover - the team lock makes this unlikely
                close = await close_of(session, team_id)
                assert close is not None  # noqa: S101
            else:
                await self._audit(
                    session,
                    "team_close.started",
                    team_id=team_id,
                    event_id=event.id,
                    target=("team_close", close.id),
                    details={
                        "closes_at": close.closes_at.isoformat(),
                        "policy": self.policy.close_policy_enabled,
                    },
                )
        elif close.closure_id != closure.id:
            await self._reclose(session, close, event, closure)
        if self.policy.close_policy_enabled:
            rows = await steps_of(session, close.id)
            for step, due in plan(
                close,
                has_environment=close.environment_id is not None,
                policy=self.policy,
                now=self.clock(),
            ).items():
                if step.value not in rows:
                    session.add(new_step(close, step, due))
        await session.commit()
        return close

    async def _reclose(
        self, session: AsyncSession, close: TeamClose, event: Event, closure: AccessClosure
    ) -> None:
        """The event was reopened and closed again: count the periods from the new close, and
        make the repository read-only again (the reopening gave it back)."""
        close.closure_id = closure.id
        close.closes_at = period_start(event, closure)
        for row in (await steps_of(session, close.id)).values():
            if row.step in TIMED_STEPS and row.state not in CLOSE_STEP_DONE:
                row.due_at = due_for(CloseStep(row.step), close.closes_at, self.policy)
            if (
                row.step == CloseStep.REPO_ARCHIVE.value
                and row.state in CLOSE_STEP_DONE
                and close.transferred_at is None
            ):
                row.state = CloseStepState.PENDING.value
                row.due_at = self.clock()
                row.attempts = 0
                row.next_attempt_at = None
                row.finished_at = None
        await self._audit(
            session,
            "team_close.reclosed",
            team_id=close.team_id,
            event_id=close.event_id,
            target=("team_close", close.id),
            details={"closes_at": close.closes_at.isoformat()},
        )

    # --- running ----------------------------------------------------------------------------

    async def run(
        self,
        session: AsyncSession,
        *,
        team_id: uuid.UUID,
        event: Event,
        env: TeamEnvironment | None,
        spec: EnvironmentSpec | None,
        parts: dict[str, TeamEnvironmentPart],
    ) -> None:
        """Start the close if it is due, then run every step that is due now."""
        closure = await current_closure(session, event)
        close = await close_of(session, team_id)
        if closure is not None and (
            close is None
            or close.closure_id != closure.id
            or (env is not None and EnvState(env.state) in CLOSABLE_STATES)
            or (self.policy.close_policy_enabled and not await steps_of(session, close.id))
        ):
            close = await self.start(
                session, team_id=team_id, event=event, closure=closure, env=env
            )
        if close is None:
            return
        if closure is None:
            log.info("team_close.paused", team_id=str(team_id), reason="event reopened")
            await self._reopen(session, close, spec)
            return
        rows = await steps_of(session, close.id)
        attempted: set[str] = set()
        for _ in range(2):  # a second pass for a step another one queued again (requeue)
            now = self.clock()
            due = [
                rows[s.value]
                for s in ORDER
                if s.value in rows
                and s.value not in attempted
                and s.value in self.steps  # not installed here: a test with a subset
                and self.due(rows[s.value], now)
            ]
            if not due:
                break
            for row in due:
                attempted.add(row.step)
                await self._attempt(session, close, row, self.steps[row.step], rows, spec, parts)
        await self._settle(session, close, env, rows)

    async def _reopen(
        self, session: AsyncSession, close: TeamClose, spec: EnvironmentSpec | None
    ) -> None:
        """The event's AI access was extended after the cut-off: give the repository back
        (un-archive it, if the close archived it). Tried again on the next run if GitHub
        can't be reached; the next close archives it again."""
        if not close.repo_archived_by_close or close.transferred_at is not None:
            return
        runner = self.steps.get(CloseStep.REPO_ARCHIVE.value)
        reopen = getattr(runner, "reopen", None)
        if reopen is None:
            return
        ctx = CloseContext(
            close=CloseSnapshot.of(close),
            step=CloseStep.REPO_ARCHIVE.value,
            attempt=1,
            now=self.clock(),
            database=self.orchestrator.database,
            spec=spec,
        )
        try:
            await reopen(ctx)
        except ReconcileError as exc:
            log.warning("team_close.reopen_failed", team_id=str(close.team_id), error=exc.message)
            return
        close.repo_archived_by_close = False
        await self._audit(
            session,
            "team_close.reopened",
            team_id=close.team_id,
            event_id=close.event_id,
            target=("team_close", close.id),
            details={"repository": "unarchived"},
        )
        await session.commit()

    async def clean_orphans(self) -> int:
        """Database copies of closes whose team is gone (deleted with its event): the
        ``team_closes`` row outlives it (``SET NULL``) exactly so its copy is deleted here.
        Returns how many were deleted."""
        drop = self.steps.get(CloseStep.DATABASE_DROP.value)
        clean = getattr(drop, "clean_staging", None)
        if clean is not None:  # plaintext left by a copy that never finished (worker start too)
            try:
                await clean()
            except ReconcileError as exc:
                log.warning("team_close.staging_cleanup_failed", error=exc.message)
        delete = getattr(drop, "delete_copy", None)
        if delete is None:
            return 0
        done = 0
        async with self.orchestrator.database.session() as session:
            rows = (
                await session.scalars(
                    select(TeamClose)
                    .where(TeamClose.team_id.is_(None))
                    .where(TeamClose.dump_key.is_not(None))
                )
            ).all()
            for close in rows:
                try:
                    await delete(close.dump_key)
                except ReconcileError as exc:
                    log.warning("team_close.orphan_cleanup_failed", error=exc.message)
                    continue
                close.dump_key = None
                close.dump_deleted_at = self.clock()
                done += 1
            await session.commit()
        if done:
            log.info("team_close.orphans_cleaned", copies=done)
        return done

    def due(self, row: TeamCloseStep, now: datetime) -> bool:
        if row.state not in DUE_STATES or row.due_at > now:
            return False
        return row.next_attempt_at is None or row.next_attempt_at <= now

    async def _attempt(
        self,
        session: AsyncSession,
        close: TeamClose,
        row: TeamCloseStep,
        runner: CloseStepRunner,
        rows: dict[str, TeamCloseStep],
        spec: EnvironmentSpec | None,
        parts: dict[str, TeamEnvironmentPart],
    ) -> None:
        orch = self.orchestrator
        step = metric_step(row.step)
        max_attempts = orch.settings.orchestrator_max_attempts
        if row.attempts >= max_attempts:  # a crashed attempt that used the last try
            await self._give_up(session, close, row, row.last_error or "The step never finished.")
            return
        row.attempts += 1
        row.state = CloseStepState.IN_PROGRESS.value
        row.last_attempt_at = self.clock()
        await session.commit()

        async def teardown(part: str) -> bool:
            found = parts.get(part)
            reconciler = orch.by_part.get(part)
            if found is None:
                return False
            if reconciler is None or spec is None:
                raise ReconcileError(
                    f"This server can't remove the team's {part} (no reconciler for it).",
                    retryable=False,
                )
            await reconciler.teardown(
                ReconcileContext(
                    spec=spec,
                    attempt=row.attempts,
                    parts={k: PartState(v.state) for k, v in parts.items()},
                    details={**(found.details or {}), "teardown": True},
                    database=orch.database,
                )
            )
            await session.delete(found)
            parts.pop(part, None)
            return True

        ctx = CloseContext(
            close=CloseSnapshot.of(close),
            step=row.step,
            attempt=row.attempts,
            now=self.clock(),
            database=orch.database,
            spec=spec,
            details=dict(row.details or {}),
            steps={k: CloseStepState(v.state) for k, v in rows.items()},
            finished={k: v.finished_at for k, v in rows.items()},
            parts={k: PartState(v.state) for k, v in parts.items()},
            teardown=teardown,
        )
        log_ = log.bind(team_id=str(close.team_id), step=step, attempt=ctx.attempt)
        error: ReconcileError | None = None
        outcome: CloseOutcome | None = None
        try:
            async with asyncio.timeout(orch.settings.orchestrator_step_timeout_seconds):
                outcome = await runner.run(ctx)
        except ReconcileError as exc:
            error = exc
        except TimeoutError:
            error = ReconcileError(
                f"This step took longer than {orch.settings.orchestrator_step_timeout_seconds:.0f}"
                " seconds and was stopped."
            )
        except Exception as exc:
            log_.exception("team_close.step_crashed", error=type(exc).__name__)
            error = ReconcileError(
                f"Unexpected error ({type(exc).__name__}). Details are in the logs."
            )

        if error is None:
            assert outcome is not None  # noqa: S101
            now = self.clock()
            for column, value in outcome.updates.items():
                setattr(close, column, value)
            row.details = {**(row.details or {}), **outcome.details}
            row.last_error = None
            row.attempts = 0
            if outcome.state == "waiting":
                row.state = CloseStepState.WAITING.value
                row.next_attempt_at = now + timedelta(seconds=outcome.recheck_after)
                log_.info("team_close.step_waiting", until=row.next_attempt_at.isoformat())
                await session.commit()
                return
            row.state = (
                CloseStepState.SUCCEEDED.value
                if outcome.state == "succeeded"
                else CloseStepState.SKIPPED.value
            )
            row.next_attempt_at = None
            row.finished_at = now
            for again in outcome.requeue:
                other = rows.get(again)
                if other is not None and other.state == CloseStepState.SUCCEEDED.value:
                    other.state = CloseStepState.PENDING.value
                    other.due_at = min(other.due_at, now)
                    other.attempts = 0
                    other.next_attempt_at = None
                    other.finished_at = None
            orch.metrics.runs.labels(step=step, outcome="succeeded").inc()
            log_.info("team_close.step_done", outcome=row.state)
            await self._audit(
                session,
                "team_close.step_done",
                team_id=close.team_id,
                event_id=close.event_id,
                target=("team_close", close.id),
                details={
                    "step": row.step,
                    "outcome": row.state,
                    **({"reason": row.details["reason"]} if "reason" in row.details else {}),
                },
            )
            await session.commit()
            return

        row.last_error = _short(error.message)
        details = {k: v for k, v in (row.details or {}).items() if k != "reason"}
        row.details = {**details, **({"reason": error.reason} if error.reason else {})}
        if not error.retryable or row.attempts >= max_attempts:
            await self._give_up(session, close, row, row.last_error)
            return
        row.state = CloseStepState.RETRYING.value
        row.next_attempt_at = self.clock() + timedelta(seconds=orch.backoff.delay(row.attempts))
        orch.metrics.runs.labels(step=step, outcome="retried").inc()
        log_.warning("team_close.step_retrying", error=row.last_error)
        await session.commit()

    async def _give_up(
        self, session: AsyncSession, close: TeamClose, row: TeamCloseStep, message: str
    ) -> None:
        step = metric_step(row.step)
        on_give_up = getattr(self.steps.get(row.step), "on_give_up", None)
        if on_give_up is not None and close.team_id is not None:
            # Leave things safe when a step stops trying (a transfer: read-only again).
            try:
                await on_give_up(
                    CloseContext(
                        close=CloseSnapshot.of(close),
                        step=row.step,
                        attempt=row.attempts,
                        now=self.clock(),
                        database=self.orchestrator.database,
                        spec=None,
                    )
                )
            except ReconcileError as exc:
                log.warning("team_close.give_up_hook_failed", step=step, error=exc.message)
        row.state = CloseStepState.FAILED.value
        row.next_attempt_at = None
        row.last_error = _short(message)
        self.orchestrator.metrics.runs.labels(step=step, outcome="failed").inc()
        self.orchestrator.metrics.failures.labels(step=step).inc()
        log.error("team_close.step_failed", team_id=str(close.team_id), step=step, error=message)
        await self._audit(
            session,
            "team_close.step_failed",
            team_id=close.team_id,
            event_id=close.event_id,
            target=("team_close", close.id),
            details={"step": row.step, "attempts": row.attempts, "error": row.last_error},
        )
        await session.commit()

    async def _settle(
        self,
        session: AsyncSession,
        close: TeamClose,
        env: TeamEnvironment | None,
        rows: dict[str, TeamCloseStep],
    ) -> None:
        failed = [r for r in rows.values() if r.state == CloseStepState.FAILED.value]
        if env is not None:
            env.last_error = (
                f"{STEP_TITLES.get(failed[0].step, failed[0].step)}: {failed[0].last_error}"
                if failed
                else None
            )
        done = bool(rows) and all(r.state in CLOSE_STEP_DONE for r in rows.values())
        if done and close.finished_at is None:
            close.finished_at = self.clock()
            if env is not None and env.state == EnvState.CLOSED.value:
                move(env, EnvState.ARCHIVED)
            await self._audit(
                session,
                "team_close.finished",
                team_id=close.team_id,
                event_id=close.event_id,
                target=("team_close", close.id),
                details={"steps": {r.step: r.state for r in rows.values()}},
            )
            log.info("team_close.finished", team_id=str(close.team_id))
        await session.commit()
        later = [
            r.next_attempt_at
            for r in rows.values()
            if r.state in (CloseStepState.RETRYING.value, CloseStepState.WAITING.value)
            and r.next_attempt_at is not None
        ]
        if later and close.team_id is not None:
            await self.orchestrator.queue(close.team_id, run_at=min(later))

    async def _audit(
        self,
        session: AsyncSession,
        action: str,
        *,
        team_id: uuid.UUID | None,
        event_id: uuid.UUID | None,
        target: tuple[str, uuid.UUID],
        details: dict[str, Any] | None = None,
    ) -> None:
        await audit.record(
            session,
            actor=SYSTEM,
            action=action,
            target_type=target[0],
            target_id=target[1],
            event_id=event_id,
            team_id=team_id,
            details=details,
        )


__all__ = [
    "ORDER",
    "STEP_TITLES",
    "CloseContext",
    "CloseOutcome",
    "ClosePolicyRunner",
    "CloseSnapshot",
    "CloseStepRunner",
    "close_of",
    "current_closure",
    "discover_close_steps",
    "register_close_step",
    "steps_of",
]
