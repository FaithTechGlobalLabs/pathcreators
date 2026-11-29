"""The orchestrator engine on a real platform database, as the least-privilege app role, with
scripted reconcilers: §6.2 states, idempotency, retries with backoff, alerts, manual retry
and re-provision, failure isolation between teams (PROV-01 … PROV-04)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.orchestrator.framework import PartResult, ReconcileContext, service
from pathcreators.orchestrator.framework.engine import (
    RECONCILE_JOB,
    EnvironmentRequestError,
    Orchestrator,
)
from pathcreators.orchestrator.framework.runner import InProcessRunner
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from tests.db._auth_support import truncate
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted, seed_team

SETTINGS = OrchestratorSettings(
    orchestrator_max_attempts=3,
    orchestrator_backoff_base_seconds=10,
    orchestrator_backoff_max_seconds=60,
    orchestrator_step_timeout_seconds=5,
)


@pytest.fixture
async def database(migrated_database_url: str, app_database_url: str) -> AsyncIterator[Database]:
    await truncate(migrated_database_url)
    db = Database(create_async_engine(app_database_url))
    yield db
    await db.dispose()


def build(
    database: Database, *reconcilers: Scripted, settings: OrchestratorSettings = SETTINGS
) -> tuple[Orchestrator, RecordingRunner, Clock]:
    runner = RecordingRunner()
    clock = Clock()
    orch = Orchestrator(database, runner, reconcilers, settings, clock=clock)
    orch.install()
    service.set_local_orchestrator(orch)
    return orch, runner, clock


@pytest.fixture(autouse=True)
def _no_local_orchestrator() -> Iterator[None]:
    yield
    service.set_local_orchestrator(None)


async def env_of(
    database: Database, team_id: uuid.UUID
) -> tuple[TeamEnvironment, dict[str, TeamEnvironmentPart]]:
    async with database.session() as s:
        env = (
            await s.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team_id))
        ).one()
        parts = (
            await s.scalars(
                select(TeamEnvironmentPart).where(TeamEnvironmentPart.environment_id == env.id)
            )
        ).all()
        return env, {p.part: p for p in parts}


async def actions(database: Database, team_id: uuid.UUID) -> list[str]:
    async with database.session() as s:
        rows = await s.execute(
            text("SELECT action FROM audit_events WHERE team_id = :t ORDER BY at, id"),
            {"t": team_id},
        )
        return [r[0] for r in rows]


def metric(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


async def test_request_creates_one_environment(database: Database) -> None:
    orch, runner, _ = build(database, Scripted("namespace"), Scripted("database", ("namespace",)))
    async with database.session() as s:
        _, team_id = await seed_team(s)
        env = await orch.request_provisioning(s, team_id)
        again = await orch.request_provisioning(s, team_id)
    assert again.id == env.id
    await asyncio.sleep(0.05)  # the job is queued from an after-commit hook
    env, parts = await env_of(database, team_id)
    assert env.state == "approved"
    assert env.namespace.endswith(team_id.hex)
    assert env.database_name.endswith(team_id.hex)
    assert {p: r.state for p, r in parts.items()} == {"namespace": "pending", "database": "pending"}
    assert [d[0] for d in runner.deferred] == [RECONCILE_JOB, RECONCILE_JOB]
    # The automatic path isn't audited at request time (the approval is); the worker audits.
    assert await actions(database, team_id) == []


async def test_outbox_entry_point_never_commits(database: Database) -> None:
    """``ensure_environment`` is what the ``team.approved`` subscriber calls: it joins the
    caller's transaction, queues only after that commits, and ignores unapproved teams."""
    orch, runner, _ = build(database, Scripted("namespace"))
    async with database.session() as s:
        event_id, team_id = await seed_team(s)
        _, pending = await seed_team(s, event_id=event_id, name="Later", status="pending")
        assert await orch.ensure_environment(s, pending) is None
        env = await orch.ensure_environment(s, team_id)
        assert env is not None
        assert s.in_transaction()
        await s.rollback()  # the dispatcher's transaction failed: nothing happened
    await asyncio.sleep(0.05)
    assert runner.deferred == []
    async with database.session() as s:
        count = (await s.execute(text("SELECT count(*) FROM team_environments"))).scalar()
        assert count == 0
        first = await orch.ensure_environment(s, team_id)
        second = await orch.ensure_environment(s, team_id)  # a redelivered event
        assert first is second
        await s.commit()
    await asyncio.sleep(0.05)
    assert {d[1]["team_id"] for d in runner.deferred} == {str(team_id)}
    async with database.session() as s:
        count = (await s.execute(text("SELECT count(*) FROM team_environments"))).scalar()
    assert count == 1
    # Approval withdrawn before a late event arrives: still a no-op.
    async with database.session() as s:
        await s.execute(text("UPDATE teams SET status = 'pending' WHERE id = :t"), {"t": team_id})
        await s.commit()
        assert await orch.ensure_environment(s, team_id) is None


async def test_only_approved_teams(database: Database) -> None:
    orch, _, _ = build(database, Scripted("namespace"))
    async with database.session() as s:
        _, team_id = await seed_team(s, status="pending")
        with pytest.raises(EnvironmentRequestError) as err:
            await orch.request_provisioning(s, team_id)
    assert err.value.code == "team_not_approved"


async def test_reaches_awaiting_repo(database: Database) -> None:
    ns, db = Scripted("namespace"), Scripted("database", ("namespace",))
    orch, _, _ = build(database, ns, db)
    before = metric("pathcreators_provisioning_runs_total", step="database", outcome="succeeded")
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert env.state == "awaiting_repo"
    assert env.db_secret_ref == f"{env.namespace}/team-db"
    assert env.last_error is None
    assert all(p.state == "succeeded" and p.succeeded_at is not None for p in parts.values())
    assert ns.calls == [("Lumen", 1, False)]
    assert await actions(database, team_id) == [
        "team_environment.provisioning_started",
        "team_environment.provisioned",
    ]
    after = metric("pathcreators_provisioning_runs_total", step="database", outcome="succeeded")
    assert after == before + 1
    # Running again changes nothing (idempotent at the engine level too).
    await orch.reconcile_team(team_id)
    assert len(ns.calls) == 1


async def test_retries_with_backoff_then_gives_up_and_alerts(database: Database) -> None:
    ns = Scripted("namespace")
    db = Scripted("database", ("namespace",), fail_teams={"Lumen": -1})
    orch, runner, clock = build(database, ns, db)
    failures = metric("pathcreators_provisioning_failures_total", step="database")
    retried = metric("pathcreators_provisioning_runs_total", step="database", outcome="retried")
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)

    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert env.state == "provisioning"
    part = parts["database"]
    assert part.state == "retrying"
    assert part.attempts == 1
    assert part.last_error == "database broke for Lumen"
    assert part.next_attempt_at is not None
    delay = (part.next_attempt_at - clock.now).total_seconds()
    assert 8 <= delay <= 12  # base 10 s, ±20 % jitter
    assert runner.deferred[-1][2] == part.next_attempt_at  # the job is scheduled for then

    await orch.reconcile_team(team_id)  # not due yet: nothing runs
    assert len(db.calls) == 1

    clock.advance(13)
    await orch.reconcile_team(team_id)
    _, parts = await env_of(database, team_id)
    second = parts["database"].next_attempt_at
    assert second is not None
    assert 16 <= (second - clock.now).total_seconds() <= 24  # doubled
    clock.advance(25)
    await orch.reconcile_team(team_id)

    env, parts = await env_of(database, team_id)
    assert [c[1] for c in db.calls] == [1, 2, 3]
    assert parts["database"].state == "failed"
    assert parts["namespace"].state == "succeeded"
    assert env.state == "failed"
    assert env.last_error == "database broke for Lumen"
    assert metric("pathcreators_provisioning_failures_total", step="database") == failures + 1
    assert (
        metric("pathcreators_provisioning_runs_total", step="database", outcome="retried")
        == retried + 2
    )
    assert (await actions(database, team_id))[-2:] == [
        "team_environment.part_failed",
        "team_environment.failed",
    ]


async def test_dependent_part_waits(database: Database) -> None:
    ns = Scripted("namespace", fail_teams={"Lumen": -1})
    db = Scripted("database", ("namespace",))
    orch, _, _ = build(database, ns, db)
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    await orch.reconcile_team(team_id)
    _, parts = await env_of(database, team_id)
    assert parts["database"].state == "pending"
    assert db.calls == []


async def test_permanent_error_skips_retries(database: Database) -> None:
    ns = Scripted("namespace", fail_teams={"Lumen": -1}, retryable=False)
    orch, _, _ = build(database, ns)
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert parts["namespace"].state == "failed"
    assert parts["namespace"].attempts == 1
    assert env.state == "failed"


async def test_unexpected_errors_never_leak_details(database: Database) -> None:
    ns = Scripted("namespace", fail_teams={"Lumen": -1}, crash=True)
    orch, _, _ = build(database, ns)
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    await orch.reconcile_team(team_id)
    _, parts = await env_of(database, team_id)
    assert (
        parts["namespace"].last_error == "Unexpected error (RuntimeError). Details are in the logs."
    )


async def test_manual_retry_and_reprovision(database: Database) -> None:
    ns = Scripted("namespace")
    db = Scripted("database", ("namespace",), fail_teams={"Lumen": -1}, retryable=False)
    orch, _, _ = build(database, ns, db)
    manager = audit.Actor.user(uuid.uuid4())
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    await orch.reconcile_team(team_id)
    env, _ = await env_of(database, team_id)
    assert env.state == "failed"

    async with database.session() as s:
        with pytest.raises(EnvironmentRequestError) as err:
            await orch.retry(s, team_id, actor=manager, part="namespace")  # it didn't fail
        assert err.value.code == "nothing_to_retry"
        await orch.retry(s, team_id, actor=manager)
    env, parts = await env_of(database, team_id)
    assert env.state == "provisioning"
    assert env.last_error is None
    assert (parts["database"].state, parts["database"].attempts) == ("pending", 0)

    db.fail_teams.clear()  # someone fixed the teams database server
    await orch.reconcile_team(team_id)
    env, _ = await env_of(database, team_id)
    assert env.state == "awaiting_repo"

    # Re-provision just the database: only that part runs again, the state stays put.
    async with database.session() as s:
        await orch.reprovision(s, team_id, "database", actor=manager)
        with pytest.raises(EnvironmentRequestError) as err:
            await orch.reprovision(s, team_id, "repo", actor=manager)
        assert err.value.status == 404
    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert env.state == "awaiting_repo"
    assert db.calls[-1] == ("Lumen", 1, True)
    assert len(ns.calls) == 1
    assert "reprovision_requested" not in parts["database"].details
    acts = await actions(database, team_id)
    assert "team_environment.retry_requested" in acts
    assert "team_environment.reprovision_requested" in acts


async def test_sweep_starts_approved_teams_and_requeues_due_parts(database: Database) -> None:
    orch, _runner, clock = build(database, Scripted("namespace", fail_teams={"Orbit": 1}))
    async with database.session() as s:
        event_id, lumen = await seed_team(s, name="Lumen")
        _, orbit = await seed_team(s, event_id=event_id, name="Orbit")
        _, pending = await seed_team(s, event_id=event_id, name="Later", status="pending")
    queued = await orch.sweep()
    assert set(queued) == {lumen, orbit}
    for team in queued:
        await orch.reconcile_team(team)
    assert (await env_of(database, lumen))[0].state == "awaiting_repo"
    assert await orch.sweep() == []  # Orbit's retry isn't due yet
    clock.advance(30)
    assert await orch.sweep() == [orbit]
    async with database.session() as s:
        count = (await s.execute(text("SELECT count(*) FROM team_environments"))).scalar()
    assert count == 2  # never one for the pending team, never a duplicate
    assert pending not in queued


async def test_concurrent_runs_for_one_team_are_serialised(database: Database) -> None:
    gate = asyncio.Event()

    class Slow(Scripted):
        async def reconcile(self, ctx: ReconcileContext) -> PartResult:
            await gate.wait()
            return await super().reconcile(ctx)

    slow = Slow("namespace")
    orch, _, _ = build(database, slow)
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    first = asyncio.create_task(orch.reconcile_team(team_id))
    await asyncio.sleep(0.2)
    await orch.reconcile_team(team_id)  # finds the lock taken and returns
    gate.set()
    await first
    assert len(slow.calls) == 1


async def test_demo_one_teams_failure_never_blocks_the_others(database: Database) -> None:
    """The story demo on the engine: several teams at once, one with a broken database. The
    others reach AwaitingRepo while it retries, then gives up and alerts."""
    settings = OrchestratorSettings(
        orchestrator_max_attempts=3,
        orchestrator_backoff_base_seconds=0.05,
        orchestrator_backoff_max_seconds=0.2,
        orchestrator_step_timeout_seconds=5,
    )
    ns = Scripted("namespace")
    db = Scripted("database", ("namespace",), fail_teams={"Broken": -1, "Flaky": 2})
    runner = InProcessRunner(concurrency=3, job_timeout=10)
    orch = Orchestrator(database, runner, [ns, db], settings)
    orch.install()
    await runner.start()
    try:
        teams: dict[str, uuid.UUID] = {}
        async with database.session() as s:
            event_id, teams["Broken"] = await seed_team(s, name="Broken")
            for name in ("Lumen", "Orbit", "Flaky", "Nova"):
                _, teams[name] = await seed_team(s, event_id=event_id, name=name)
            for team_id in teams.values():
                await orch.request_provisioning(s, team_id)
        async with asyncio.timeout(20):
            while True:
                await runner.wait_idle(20)
                states = {n: (await env_of(database, t))[0].state for n, t in teams.items()}
                if all(v in ("awaiting_repo", "failed") for v in states.values()):
                    break
                await asyncio.sleep(0.05)
    finally:
        await runner.stop()
    assert states == {
        "Broken": "failed",
        "Lumen": "awaiting_repo",
        "Orbit": "awaiting_repo",
        "Flaky": "awaiting_repo",
        "Nova": "awaiting_repo",
    }
    assert [c[1] for c in db.calls if c[0] == "Broken"] == [1, 2, 3]
    assert [c[1] for c in db.calls if c[0] == "Flaky"] == [1, 2, 3]


# --- removal: withdrawn or rejected before the event ---------------------------------------


async def set_status(database: Database, team_id: uuid.UUID, status: str) -> None:
    async with database.session() as s:
        await s.execute(
            text(
                "UPDATE teams SET status = CAST(:s AS varchar),"
                " withdrawn_at = CASE WHEN CAST(:s AS varchar) = 'withdrawn' THEN now() END"
                " WHERE id = :t"
            ),
            {"s": status, "t": team_id},
        )
        await s.commit()


async def provisioned(
    database: Database, *parts: Scripted
) -> tuple[Orchestrator, Clock, uuid.UUID]:
    orch, _, clock = build(database, *parts)
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
    await orch.reconcile_team(team_id)
    assert (await env_of(database, team_id))[0].state == "awaiting_repo"
    return orch, clock, team_id


@pytest.mark.parametrize("status", ["withdrawn", "rejected"])
async def test_withdrawn_or_rejected_team_is_removed(database: Database, status: str) -> None:
    ns, db = Scripted("namespace"), Scripted("database", ("namespace",))
    orch, _, team_id = await provisioned(database, ns, db)
    await set_status(database, team_id, status)
    async with database.session() as s:  # what the outbox subscriber does
        assert await service.request_removal(s, team_id) is not None
        await s.commit()
    await orch.reconcile_team(team_id)
    async with database.session() as s:
        count = (await s.execute(text("SELECT count(*) FROM team_environments"))).scalar()
    assert count == 0
    assert db.torn_down == [("Lumen", 1)]
    assert ns.torn_down == [("Lumen", 1)]  # database first, then the namespace
    assert (await actions(database, team_id))[-2:] == [
        "team_environment.removal_started",
        "team_environment.removed",
    ]
    # Idempotent: a redelivered event finds nothing to remove.
    async with database.session() as s:
        assert await service.request_removal(s, team_id) is None
    await orch.reconcile_team(team_id)


async def test_the_sweep_finds_removals_without_the_event(database: Database) -> None:
    orch, _, team_id = await provisioned(
        database, Scripted("namespace"), Scripted("database", ("namespace",))
    )
    await set_status(database, team_id, "withdrawn")
    assert await orch.sweep() == [team_id]


async def test_failed_removal_then_reapproval_provisions_again(database: Database) -> None:
    ns = Scripted("namespace")
    db = Scripted("database", ("namespace",), fail_teardown={"Lumen": -1})
    orch, clock, team_id = await provisioned(database, ns, db)
    await set_status(database, team_id, "rejected")
    for _ in range(3):
        await orch.reconcile_team(team_id)
        clock.advance(120)
    env, parts = await env_of(database, team_id)
    assert env.state == "removing"
    assert parts["database"].state == "failed"
    assert parts["database"].details.get("teardown_failed") is True
    assert parts["namespace"].state == "pending"  # waits for the database to go first
    assert env.last_error == "database teardown broke for Lumen"
    assert ns.torn_down == []

    await set_status(database, team_id, "approved")  # the manager changes their mind
    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert env.state == "awaiting_repo"
    assert all(p.state == "succeeded" for p in parts.values())
    assert [c[2] for c in db.calls] == [False, False]
    assert "team_environment.removal_cancelled" in await actions(database, team_id)


async def test_no_removal_after_the_event_started(database: Database) -> None:
    ns = Scripted("namespace")
    orch, _, team_id = await provisioned(database, ns)
    async with database.session() as s:
        await s.execute(
            text("UPDATE team_environments SET state = 'active' WHERE team_id = :t"), {"t": team_id}
        )
        await s.commit()
    await set_status(database, team_id, "withdrawn")
    async with database.session() as s:
        await service.request_removal(s, team_id)
        await s.commit()
    await orch.reconcile_team(team_id)
    assert ns.torn_down == []  # E13's close policy decides
    assert (await env_of(database, team_id))[0].state == "active"


async def test_a_crashed_attempt_still_counts(database: Database) -> None:
    ns = Scripted("namespace")
    orch, _, _ = build(database, ns)
    async with database.session() as s:
        _, team_id = await seed_team(s)
        await orch.request_provisioning(s, team_id)
        # A worker died mid-step three times: every attempt was counted before running.
        await s.execute(
            text(
                "UPDATE team_environment_parts SET state = 'in_progress', attempts = 3,"
                " last_error = NULL"
            )
        )
        await s.commit()
    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert parts["namespace"].state == "failed"
    assert ns.calls == []
    assert env.state == "failed"
