"""Requests about team environments, as database writes only.

Everything here runs in any process (the API, an outbox subscriber, the worker) and needs no
cluster or teams-database credentials: it records the desired state and the worker's
orchestrator (``engine.py``) carries it out. When an orchestrator runs in this same process
(local development and tests), the job is also queued right after the commit; otherwise the
worker's periodic sweep picks the change up.

* ``ensure_environment`` / ``request_removal``: the outbox entry points (``subscribers.py``).
  They **never commit or roll back** the session they're given, re-read the team's current
  status (events can be retried out of order), and are idempotent.
* ``retry``, ``reprovision``, ``request_maintenance``: console actions. They take the team's
  advisory lock without waiting (``busy`` if a job holds it), commit, and are audited.
* **Scheduling** (E13.S3 decision): an environment is recorded at approval, but the worker
  provisions it only from ``window_opens_at - spend_provisioning_lead_hours`` (E13.S3's
  ``SpendSettings``, so the spend model's ceiling holds; ``scheduled_for``); approved later
  than that, at once.
* ``request_part``: the team asks for a team-requested part (the leader's **Create
  repository**, E07.S2). Same rules; it moves ``AwaitingRepo`` to ``CreatingRepo``.

Once the team's event is closed (E13.S2: its cut-off is recorded), nothing here provisions
again: ``ensure_environment`` creates nothing, and retry, re-provision and the team's request
are refused with ``event_closed``. What is left belongs to the close policy (``close.py``).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import event, exists, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team, TeamStatus
from pathcreators.gateway.window.models import AccessClosure
from pathcreators.orchestrator.framework.reconciler import registered_parts, requested_parts
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.state.machine import (
    CLOSED_STATES,
    REMOVABLE_STATES,
    EnvState,
    PartState,
    check_transition,
)
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from pathcreators.orchestrator.state.names import team_names

if TYPE_CHECKING:
    from pathcreators.orchestrator.framework.engine import Orchestrator

log = structlog.get_logger(__name__)

SYSTEM = audit.Actor.system("orchestrator")
MAINTENANCE_ACTIONS = ("cleanup", "compact", "end", "check")

_local: Orchestrator | None = None
_background: set[asyncio.Task[None]] = set()


class EnvironmentRequestError(Exception):
    """A request that can't be done; ``code`` and ``message`` go to the API."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def set_local_orchestrator(orchestrator: Orchestrator | None) -> None:
    """The orchestrator running in this process, if any (set by whoever starts it)."""
    global _local
    _local = orchestrator


def local_orchestrator() -> Orchestrator | None:
    return _local


def lock_key(team_id: uuid.UUID) -> int:
    """The team's advisory-lock key, shared by the job and the console actions."""
    return int.from_bytes(team_id.bytes[:8], "big", signed=True)


def queue_after_commit(session: AsyncSession, team_id: uuid.UUID) -> None:
    """Queue the team's job once ``session`` commits, if an orchestrator runs here."""
    orchestrator = _local
    if orchestrator is None:
        return
    loop = asyncio.get_running_loop()

    def queue(_session: object) -> None:
        task = loop.create_task(orchestrator.queue(team_id))
        _background.add(task)
        task.add_done_callback(_background.discard)

    event.listen(session.sync_session, "after_commit", queue, once=True)


def provisioning_lead() -> timedelta:
    """How long before AI access opens a team is provisioned: E13.S3's
    ``spend_provisioning_lead_hours``, the same lead the spend model counts hosting from."""
    from pathcreators.settings import get_settings
    from pathcreators.spend.settings import SpendSettings

    return timedelta(hours=get_settings(SpendSettings).spend_provisioning_lead_hours)


def provisioning_starts_at(event: Event, lead: timedelta) -> datetime:
    """When a team of ``event`` may be provisioned: its AI window's opening minus the lead
    time. A team approved later than that is provisioned at once."""
    return event.window_opens_at - lead


def scheduled_for(
    env: TeamEnvironment, event: Event, lead: timedelta, now: datetime
) -> datetime | None:
    """The time an approved environment's provisioning is scheduled for, while it waits for
    the lead time; None once it may start (or has started). Worked out from the event's window
    each time, so a window change or a re-approval re-schedules it."""
    if env.state != EnvState.APPROVED.value:
        return None
    starts = provisioning_starts_at(event, lead)
    return starts if starts > now else None


async def event_closed(session: AsyncSession, event_id: uuid.UUID) -> bool:
    """The event's current window has closed and its cut-off is recorded (E13.S1): from now
    on the event is closed for the orchestrator (E13.S2)."""
    return bool(
        await session.scalar(
            select(
                exists().where(
                    AccessClosure.event_id == Event.id,
                    AccessClosure.window_closes_at == Event.window_closes_at,
                )
            ).where(Event.id == event_id)
        )
    )


EVENT_CLOSED_MESSAGE = (
    "This team's event has closed, so its hosting isn't set up or changed any more. What "
    "happens to its repository, app and database now follows the close policy."
)


def when_text(moment: datetime) -> str:
    """``Tuesday 1 December 2026 at 18:00 UTC``: plain, for an API message."""
    at = moment.astimezone(UTC)
    return f"{at:%A} {at.day} {at:%B %Y} at {at:%H:%M} UTC"


async def _refuse_scheduled(session: AsyncSession, env: TeamEnvironment) -> None:
    """An approved environment waiting for the provisioning lead time: say when it is set up,
    instead of "not ready" or "nothing to retry"."""
    if env.state != EnvState.APPROVED.value:
        return
    event = await session.get(Event, env.event_id)
    if event is None:
        return
    when = scheduled_for(env, event, provisioning_lead(), datetime.now(UTC))
    if when is not None:
        raise EnvironmentRequestError(
            "scheduled",
            f"This team's hosting space and database are scheduled for {when_text(when)}, a "
            "few days before AI access opens, so nothing costs money before then. This becomes "
            "possible once they are set up.",
        )


async def check_not_scheduled(session: AsyncSession, team_id: uuid.UUID) -> None:
    """Raise ``scheduled`` (with the time) if the team's environment waits for the
    provisioning lead time. For callers that would otherwise say "not ready"."""
    env = await environment_of(session, team_id)
    if env is not None:
        await _refuse_scheduled(session, env)


async def _refuse_closed(session: AsyncSession, env: TeamEnvironment) -> None:
    if EnvState(env.state) in CLOSED_STATES or await event_closed(session, env.event_id):
        raise EnvironmentRequestError("event_closed", EVENT_CLOSED_MESSAGE)


def new_part(env: TeamEnvironment, part: str) -> TeamEnvironmentPart:
    return TeamEnvironmentPart(
        environment_id=env.id, part=part, state=PartState.PENDING.value, attempts=0, details={}
    )


def requeue(row: TeamEnvironmentPart, *, reprovision: bool = False) -> None:
    """Back to ``pending`` with a fresh set of attempts (a person asked, or it's re-approved)."""
    row.state = PartState.PENDING.value
    row.attempts = 0
    row.next_attempt_at = None
    row.last_error = None
    details = {
        k: v
        for k, v in (row.details or {}).items()
        if k not in ("reprovision_requested", "teardown", "teardown_failed")
    }
    row.details = details | ({"reprovision_requested": True} if reprovision else {})


def move(env: TeamEnvironment, target: EnvState) -> None:
    env.state = check_transition(env.state, target).value


async def environment_of(session: AsyncSession, team_id: uuid.UUID) -> TeamEnvironment | None:
    return (
        await session.scalars(
            select(TeamEnvironment)
            .where(TeamEnvironment.team_id == team_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()


async def parts_of(
    session: AsyncSession, environment_id: uuid.UUID
) -> dict[str, TeamEnvironmentPart]:
    rows = (
        await session.scalars(
            select(TeamEnvironmentPart)
            .where(TeamEnvironmentPart.environment_id == environment_id)
            .execution_options(populate_existing=True)
        )
    ).all()
    return {r.part: r for r in rows}


async def create_environment(
    session: AsyncSession,
    team: Team,
    *,
    settings: OrchestratorSettings,
    actor: audit.Actor,
    parts: list[str] | None = None,
) -> TeamEnvironment:
    """Add the environment row and its parts to ``session`` (flushes, never commits)."""
    event_row = await session.get(Event, team.event_id)
    assert event_row is not None  # noqa: S101  (foreign key)
    names = team_names(
        team_id=team.id,
        event_name=event_row.name,
        team_name=team.name,
        namespace_prefix=settings.orchestrator_namespace_prefix,
        database_prefix=settings.orchestrator_database_prefix,
    )
    env = TeamEnvironment(
        id=uuid.uuid4(),
        team_id=team.id,
        event_id=team.event_id,
        state=EnvState.APPROVED.value,
        namespace=names.namespace,
        database_name=names.database,
    )
    session.add(env)
    for part in registered_parts() if parts is None else parts:
        session.add(new_part(env, part))
    if actor.type == "user":
        # A person's click is audited here. The automatic path (team.approved, the sweep) is
        # already audited as the approval itself, and the worker audits what it does.
        await audit.record(
            session,
            actor=actor,
            action="team_environment.provisioning_requested",
            target_type="team_environment",
            target_id=env.id,
            event_id=env.event_id,
            team_id=env.team_id,
            details={"namespace": env.namespace, "database": env.database_name},
        )
    await session.flush()
    log.info("orchestrator.environment_created", team_id=str(team.id), namespace=env.namespace)
    return env


async def _team_for_share(session: AsyncSession, team_id: uuid.UUID) -> Team | None:
    """The team as it is now, locked against a concurrent status change until commit."""
    return (
        await session.scalars(
            select(Team)
            .where(Team.id == team_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()


async def ensure_environment(
    session: AsyncSession,
    team_id: uuid.UUID,
    *,
    settings: OrchestratorSettings | None = None,
    actor: audit.Actor = SYSTEM,
    parts: list[str] | None = None,
) -> TeamEnvironment | None:
    """The ``team.approved`` entry point. Never commits or rolls back ``session``.

    Reads the team ``FOR SHARE``: for a team that isn't approved now it does nothing and
    returns ``None``. An existing environment is returned as it is (one being removed is
    turned back by the worker when it sees the team approved again). A creation race is
    absorbed in a savepoint. The job is queued after the caller commits."""
    from pathcreators.settings import get_settings

    settings = settings or get_settings(OrchestratorSettings)
    team = await _team_for_share(session, team_id)
    if team is None or team.status != TeamStatus.APPROVED.value:
        log.info("orchestrator.not_approved", team_id=str(team_id))
        return None
    env = await environment_of(session, team_id)
    if env is None:
        if await event_closed(session, team.event_id):
            log.info("orchestrator.event_closed", team_id=str(team_id))
            return None
        try:
            async with session.begin_nested():
                env = await create_environment(
                    session, team, settings=settings, actor=actor, parts=parts
                )
        except IntegrityError:  # created at the same moment by the sweep or a click
            env = await environment_of(session, team_id)
            assert env is not None  # noqa: S101
    queue_after_commit(session, team_id)
    return env


async def request_removal(
    session: AsyncSession, team_id: uuid.UUID, *, actor: audit.Actor = SYSTEM
) -> TeamEnvironment | None:
    """The ``team.withdrawn`` / ``team.rejected`` entry point. Never commits or rolls back.

    Does nothing if the team is approved again by now or has no environment. Otherwise it
    records the request; the worker removes the namespace and database, then the row. After
    the event has started, removal is the close policy's job (E13), so this only logs."""
    team = await _team_for_share(session, team_id)
    if team is None or team.status == TeamStatus.APPROVED.value:
        return None
    env = await environment_of(session, team_id)
    if env is None:
        return None
    if EnvState(env.state) not in REMOVABLE_STATES | {EnvState.REMOVING}:
        log.warning("orchestrator.removal_after_event_start", team_id=str(team_id), state=env.state)
        return env
    if actor.type != "user":  # the withdrawal or rejection itself is audited; the worker
        queue_after_commit(session, team_id)  # audits the removal (started, removed)
        return env
    await audit.record(
        session,
        actor=actor,
        action="team_environment.removal_requested",
        target_type="team_environment",
        target_id=env.id,
        event_id=env.event_id,
        team_id=env.team_id,
        details={"team_status": team.status},
    )
    queue_after_commit(session, team_id)
    return env


async def lock_or_busy(session: AsyncSession, team_id: uuid.UUID) -> None:
    got = (
        await session.execute(
            text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": lock_key(team_id)}
        )
    ).scalar()
    if not got:
        raise EnvironmentRequestError(
            "busy", "This team's environment is being worked on right now. Try again in a minute."
        )


async def _require(session: AsyncSession, team_id: uuid.UUID) -> TeamEnvironment:
    env = await environment_of(session, team_id)
    if env is None:
        raise EnvironmentRequestError(
            "no_environment", "This team has no environment yet. Start provisioning first.", 404
        )
    return env


async def request_provisioning(
    session: AsyncSession,
    team_id: uuid.UUID,
    *,
    settings: OrchestratorSettings | None = None,
    actor: audit.Actor = SYSTEM,
) -> TeamEnvironment:
    """The console's "Start provisioning": ``ensure_environment`` that explains a refusal and
    commits."""
    if await session.get(Team, team_id) is None:
        raise EnvironmentRequestError("not_found", "We can't find that team.", 404)
    team = await session.get(Team, team_id)
    if team is not None and await event_closed(session, team.event_id):
        raise EnvironmentRequestError("event_closed", EVENT_CLOSED_MESSAGE)
    env = await ensure_environment(session, team_id, settings=settings, actor=actor)
    if env is None:
        await session.rollback()
        raise EnvironmentRequestError(
            "team_not_approved", "Only approved teams get a hosting space and a database."
        )
    await session.commit()
    return env


async def retry(
    session: AsyncSession, team_id: uuid.UUID, *, actor: audit.Actor, part: str | None = None
) -> TeamEnvironment:
    """Queue every failed (or still retrying) part again, with a fresh set of attempts. A
    ``Failed`` environment goes back to ``Provisioning`` (§6.2). Works for a failed removal
    too: the teardown starts over."""
    env = await _require(session, team_id)
    await _refuse_closed(session, env)
    await _refuse_scheduled(session, env)
    await lock_or_busy(session, team_id)
    parts = await parts_of(session, env.id)
    chosen = [p for p in parts.values() if part is None or p.part == part]
    if part is not None and not chosen:
        raise EnvironmentRequestError("unknown_part", f"There is no part called {part!r}.", 404)
    retryable = [p for p in chosen if p.state in (PartState.FAILED.value, PartState.RETRYING.value)]
    if not retryable:
        raise EnvironmentRequestError(
            "nothing_to_retry", "Nothing has failed, so there is nothing to retry."
        )
    removing = env.state == EnvState.REMOVING.value
    for p in retryable:
        requeue(p)
        if removing:  # keep it a teardown, with fresh attempts
            p.details = {**p.details, "teardown": True}
    if env.state == EnvState.FAILED.value:
        move(env, EnvState.PROVISIONING)
    env.last_error = None
    await audit.record(
        session,
        actor=actor,
        action="team_environment.retry_requested",
        target_type="team_environment",
        target_id=env.id,
        event_id=env.event_id,
        team_id=env.team_id,
        details={"parts": sorted(p.part for p in retryable)},
    )
    queue_after_commit(session, team_id)
    await session.commit()
    return env


async def reprovision(
    session: AsyncSession, team_id: uuid.UUID, part: str, *, actor: audit.Actor
) -> TeamEnvironment:
    """Run one part again from the start, even if it succeeded (PROV-03), e.g. just the
    database after someone deleted it by hand. Reconcilers are idempotent, so this repairs
    what is missing and leaves the rest."""
    if part not in registered_parts(include_requested=True):
        raise EnvironmentRequestError("unknown_part", f"There is no part called {part!r}.", 404)
    env = await _require(session, team_id)
    await _refuse_closed(session, env)
    await _refuse_scheduled(session, env)
    if env.state == EnvState.REMOVING.value:
        raise EnvironmentRequestError("removing", "This team's environment is being removed.")
    await lock_or_busy(session, team_id)
    parts = await parts_of(session, env.id)
    row = parts.get(part)
    if row is None and part in requested_parts():
        raise EnvironmentRequestError(
            "not_requested", "The team hasn't asked for this yet, so there is nothing to redo."
        )
    if row is None:
        row = new_part(env, part)
        session.add(row)
    requeue(row, reprovision=True)
    if env.state == EnvState.FAILED.value:
        move(env, EnvState.PROVISIONING)
    await audit.record(
        session,
        actor=actor,
        action="team_environment.reprovision_requested",
        target_type="team_environment",
        target_id=env.id,
        event_id=env.event_id,
        team_id=env.team_id,
        details={"part": part},
    )
    queue_after_commit(session, team_id)
    await session.commit()
    return env


async def request_part(
    session: AsyncSession,
    team_id: uuid.UUID,
    part: str,
    *,
    actor: audit.Actor,
    details: dict[str, object] | None = None,
) -> TeamEnvironment:
    """The team asks for a team-requested part (E07.S2: the repository). Commits.

    * ``AwaitingRepo``: the part is queued and the environment moves to ``CreatingRepo``;
    * ``Failed`` because this part gave up: it is queued again with fresh attempts and the
      environment goes back to ``Provisioning`` (§6.2 "retry"), from where the worker takes it
      to ``Ready``;
    * already asked for (``CreatingRepo`` onwards): ``already_requested``;
    * otherwise: ``not_ready``.

    ``details`` (non-secret) are merged into the part's details for the reconciler and the
    console."""
    if part not in requested_parts():
        raise EnvironmentRequestError("unknown_part", f"There is no part called {part!r}.", 404)
    env = await _require(session, team_id)
    await _refuse_closed(session, env)
    await _refuse_scheduled(session, env)
    await lock_or_busy(session, team_id)
    parts = await parts_of(session, env.id)
    row = parts.get(part)
    state = EnvState(env.state)
    if state is EnvState.AWAITING_REPO:
        if row is None:
            row = new_part(env, part)
            session.add(row)
        requeue(row)
        move(env, EnvState.CREATING_REPO)
    elif state is EnvState.FAILED and row is not None and row.state == PartState.FAILED.value:
        requeue(row)
        move(env, EnvState.PROVISIONING)
        env.last_error = None
    elif row is not None:
        raise EnvironmentRequestError("already_requested", "That has been asked for already.")
    else:
        raise EnvironmentRequestError(
            "not_ready",
            "The team's hosting space and database aren't ready yet. This becomes possible "
            "once they are.",
        )
    row.details = {**(row.details or {}), **(details or {})}
    await audit.record(
        session,
        actor=actor,
        action="team_environment.part_requested",
        target_type="team_environment",
        target_id=env.id,
        event_id=env.event_id,
        team_id=env.team_id,
        details={"part": part, "state": env.state},
    )
    queue_after_commit(session, team_id)
    await session.commit()
    return env


async def request_maintenance(
    session: AsyncSession, team_id: uuid.UUID, action: str, *, actor: audit.Actor
) -> TeamEnvironment:
    """Ask the worker to run a database maintenance action (cleanup window, compact, end,
    check). Runs as a job, never inside the HTTP request: ``compact`` can take minutes."""
    if action not in MAINTENANCE_ACTIONS:
        raise EnvironmentRequestError("unknown_action", f"Unknown action {action!r}.", 422)
    env = await _require(session, team_id)
    await _refuse_scheduled(session, env)
    await lock_or_busy(session, team_id)
    parts = await parts_of(session, env.id)
    database = parts.get("database")
    if database is None or database.state != PartState.SUCCEEDED.value:
        raise EnvironmentRequestError("database_not_ready", "The team's database isn't set up yet.")
    env.database_maintenance_action = action
    env.database_maintenance_requested_at = datetime.now(UTC)
    await audit.record(
        session,
        actor=actor,
        action="team_environment.database_maintenance_requested",
        target_type="team_environment",
        target_id=env.id,
        event_id=env.event_id,
        team_id=env.team_id,
        details={"action": action},
    )
    queue_after_commit(session, team_id)
    await session.commit()
    return env
