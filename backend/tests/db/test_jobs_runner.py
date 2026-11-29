"""The Procrastinate ``JobRunner`` on a real database, as the least-privilege app role (E05.S3
T1): jobs run, failures retry with backoff and then stop, locks deduplicate, runs are timed
out and counted, and the outbox is dispatched by the worker."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from prometheus_client import REGISTRY
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.jobs.builtin import OUTBOX_JOB, dispatch_outbox, enqueue_dispatch
from pathcreators.jobs.registry import JobContext
from pathcreators.jobs.runner import ProcrastinateRunner, Retry, UnknownJobError
from pathcreators.outbox import DomainEvent

pytestmark = pytest.mark.db


async def _clear_queue(owner_url: str) -> None:
    engine = create_async_engine(owner_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE procrastinate.procrastinate_jobs CASCADE"))
        await conn.execute(text("TRUNCATE outbox_events CASCADE"))
    await engine.dispose()


@pytest.fixture
async def database(app_database_url: str) -> AsyncIterator[Database]:
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert database is not None
    yield database
    await database.dispose()


@pytest.fixture
async def runner(
    migrated_database_url: str, app_database_url: str
) -> AsyncIterator[ProcrastinateRunner]:
    await _clear_queue(migrated_database_url)
    runner = ProcrastinateRunner.for_database(
        app_database_url, application_name="pytest", pool_size=4, concurrency=2
    )
    await runner.open()
    yield runner
    await runner.close()


async def statuses(runner: ProcrastinateRunner, name: str) -> list[tuple[str, int]]:
    rows = await runner.app.connector.execute_query_all_async(
        "SELECT status::text AS status, attempts FROM procrastinate_jobs "
        "WHERE task_name = %(name)s ORDER BY id",
        name=name,
    )
    return [(str(r["status"]), int(r["attempts"])) for r in rows]


async def work(runner: ProcrastinateRunner, rounds: int = 20) -> None:
    """Run jobs until none is due within the next second (a retry with no backoff is due
    "now" by the Python clock, which can be a hair ahead of the database's)."""
    for _ in range(rounds):
        await runner.run_until_idle()
        due = await runner.app.connector.execute_query_one_async(
            "SELECT count(*) AS n FROM procrastinate_jobs WHERE status = 'todo' "
            "AND (scheduled_at IS NULL OR scheduled_at <= now() + interval '1 second')"
        )
        if not due["n"]:
            return
        await asyncio.sleep(0.1)


def runs(name: str, outcome: str) -> float:
    value = REGISTRY.get_sample_value(
        "pathcreators_job_runs_total", {"job_name": name, "outcome": outcome}
    )
    return value or 0.0


async def test_a_deferred_job_runs_with_its_payload(runner: ProcrastinateRunner) -> None:
    seen: list[dict[str, Any]] = []

    async def echo(payload: dict[str, Any]) -> None:
        seen.append(payload)

    runner.register("test.echo", echo)
    before = runs("test.echo", "succeeded")
    await runner.defer("test.echo", {"team_id": "t-1"})
    await work(runner)
    assert seen == [{"team_id": "t-1"}]
    assert await statuses(runner, "test.echo") == [("succeeded", 1)]
    assert runs("test.echo", "succeeded") == before + 1


async def test_failures_are_retried_with_backoff_then_succeed(
    runner: ProcrastinateRunner,
) -> None:
    calls = 0

    async def flaky(payload: dict[str, Any]) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise ConnectionError("the database blipped")

    runner.register("test.flaky", flaky, retry=Retry(max_attempts=5, base_seconds=0))
    failed_before = runs("test.flaky", "failed")
    await runner.defer("test.flaky")
    await work(runner)
    assert calls == 3
    assert await statuses(runner, "test.flaky") == [("succeeded", 3)]
    assert runs("test.flaky", "failed") == failed_before + 2


async def test_a_retry_waits_for_its_backoff(runner: ProcrastinateRunner) -> None:
    async def broken(payload: dict[str, Any]) -> None:
        raise ConnectionError("down")

    runner.register("test.backoff", broken, retry=Retry(max_attempts=5, base_seconds=30))
    await runner.defer("test.backoff")
    await work(runner)
    rows = await runner.app.connector.execute_query_all_async(
        "SELECT status::text AS status, attempts, scheduled_at - now() AS wait "
        "FROM procrastinate_jobs WHERE task_name = 'test.backoff'"
    )
    assert len(rows) == 1
    assert rows[0]["status"] == "todo"
    assert rows[0]["attempts"] == 1
    assert timedelta(seconds=25) < rows[0]["wait"] <= timedelta(seconds=30)


async def test_a_job_that_keeps_failing_stops_after_its_attempts(
    runner: ProcrastinateRunner,
) -> None:
    calls = 0

    async def broken(payload: dict[str, Any]) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("always")

    runner.register("test.broken", broken, retry=Retry(max_attempts=3, base_seconds=0))
    await runner.defer("test.broken")
    await work(runner)
    assert calls == 3
    assert await statuses(runner, "test.broken") == [("failed", 3)]


async def test_without_retry_a_failure_is_dropped(runner: ProcrastinateRunner) -> None:
    async def broken(payload: dict[str, Any]) -> None:
        raise RuntimeError("once")

    runner.register("test.once", broken)
    await runner.defer("test.once")
    await work(runner)
    assert await statuses(runner, "test.once") == [("failed", 1)]


async def test_a_run_over_its_time_limit_fails(runner: ProcrastinateRunner) -> None:
    async def slow(payload: dict[str, Any]) -> None:
        await asyncio.sleep(5)

    runner.register("test.slow", slow, timeout=0.2)
    await runner.defer("test.slow")
    await work(runner)
    assert await statuses(runner, "test.slow") == [("failed", 1)]


async def test_a_lock_keeps_one_waiting_job_due_at_the_earlier_time(
    runner: ProcrastinateRunner,
) -> None:
    async def noop(payload: dict[str, Any]) -> None:
        return None

    runner.register("test.locked", noop)
    later = datetime.now(UTC) + timedelta(hours=1)
    sooner = datetime.now(UTC) + timedelta(minutes=5)
    await runner.defer("test.locked", {"n": 1}, lock="team:1", run_at=later)
    await runner.defer("test.locked", {"n": 2}, lock="team:1", run_at=sooner)
    await runner.defer("test.locked", {"n": 3}, lock="team:1", run_at=later)
    rows = await runner.app.connector.execute_query_all_async(
        "SELECT args, scheduled_at FROM procrastinate_jobs WHERE task_name = 'test.locked'"
    )
    assert len(rows) == 1
    assert rows[0]["args"] == {"n": 1}
    assert abs(rows[0]["scheduled_at"] - sooner) < timedelta(seconds=1)
    await runner.defer("test.locked", {"n": 4}, lock="team:1")  # now
    await work(runner)
    assert await statuses(runner, "test.locked") == [("succeeded", 1)]


async def test_unknown_jobs_are_refused_by_a_worker_but_queued_by_the_api(
    runner: ProcrastinateRunner, app_database_url: str
) -> None:
    async def noop(payload: dict[str, Any]) -> None:
        return None

    runner.register("test.known", noop)
    with pytest.raises(UnknownJobError):
        await runner.defer("test.unknown")
    api = ProcrastinateRunner.for_database(app_database_url, application_name="api", pool_size=2)
    await api.open()
    try:
        await api.defer("test.known")  # the API has no handlers: it only queues
    finally:
        await api.close()
    await work(runner)
    assert await statuses(runner, "test.known") == [("succeeded", 1)]


async def test_periodic_jobs_are_scheduled_with_cron(runner: ProcrastinateRunner) -> None:
    async def noop(payload: dict[str, Any]) -> None:
        return None

    runner.register("test.every", noop, every=300)
    periodic = runner.app.periodic_registry.periodic_tasks[("test.every", "test.every")]
    assert periodic.cron == "*/5 * * * *"
    assert periodic.configure_kwargs["queueing_lock"] == "periodic:test.every"


async def test_queue_depth_counts_jobs_due_now(runner: ProcrastinateRunner) -> None:
    async def noop(payload: dict[str, Any]) -> None:
        return None

    runner.register("test.depth", noop)
    await runner.defer("test.depth")
    await runner.defer("test.depth", run_at=datetime.now(UTC) + timedelta(hours=1))
    assert await runner.queue_depth() == {"default": 1}
    await runner.report_queue_depth()
    assert REGISTRY.get_sample_value("pathcreators_job_queue_depth", {"queue": "default"}) == 1


async def test_the_worker_dispatches_the_outbox(
    runner: ProcrastinateRunner, database: Database
) -> None:
    seen: list[str] = []
    fail_first = {"left": 1}

    async def react(db: Any, event: DomainEvent) -> None:
        if fail_first["left"]:
            fail_first["left"] -= 1
            raise RuntimeError("not yet")
        seen.append(event.type)

    outbox.register_subscriber("test-jobs-react", ["test.jobs_happened"], react)
    try:
        runner.register(
            OUTBOX_JOB,
            lambda payload: dispatch_outbox(JobContext(database, runner), payload),
            retry=Retry(max_attempts=3, base_seconds=0),
        )
        async with database.session() as db:
            await outbox.emit(db, "test.jobs_happened", payload={"n": 1})
            await db.commit()
        await enqueue_dispatch(runner)(database)  # what after_commit runs
        await work(runner)
        # The subscriber failed once: the dispatch run queued itself for the retry.
        rows = await runner.app.connector.execute_query_all_async(
            "SELECT status::text AS status, scheduled_at FROM procrastinate_jobs "
            "WHERE task_name = %(name)s AND status = 'todo'",
            name=OUTBOX_JOB,
        )
        assert len(rows) == 1
        assert rows[0]["scheduled_at"] is not None
        assert seen == []
        await runner.app.connector.execute_query_async(
            "UPDATE procrastinate_jobs SET scheduled_at = now() WHERE status = 'todo'"
        )
        async with database.session() as db:
            await db.execute(text("UPDATE outbox_events SET next_attempt_at = now()"))
            await db.commit()
        await work(runner)
        assert seen == ["test.jobs_happened"]
    finally:
        outbox.unregister_subscriber("test-jobs-react")


async def _kill_mid_job(app_database_url: str, marker: Path) -> None:
    """Run ``test.stall`` in another worker process and SIGKILL it mid-job: no graceful
    stop, no status written, the job stays in "doing" holding its lock."""
    worker = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.db._stall_worker",
        app_database_url,
        str(marker),
        cwd=Path(__file__).parents[2],
    )
    try:
        async with asyncio.timeout(60):
            while not await asyncio.to_thread(marker.exists):  # noqa: ASYNC110 - another process
                await asyncio.sleep(0.1)
    finally:
        worker.kill()
        await worker.wait()


@pytest.mark.parametrize("follow_up", [False, True])
async def test_a_job_left_by_a_killed_worker_is_retried_and_its_lock_freed(
    runner: ProcrastinateRunner, app_database_url: str, tmp_path: Path, follow_up: bool
) -> None:
    """A worker killed mid-job (an upgrade, OOM, a lost node) leaves it in "doing" with its
    lock. Once its heartbeat is stale, ``retry_stalled`` frees it: the job runs again, or, when
    a newer job with the same lock already waits to do the same work, it is closed and the
    newer one runs (the JobRunner's one-waiting-job-per-lock rule)."""
    runs: list[int] = []

    async def stall(payload: dict[str, Any]) -> None:
        runs.append(int(payload["n"]))

    runner.register("test.stall", stall)
    await runner.defer("test.stall", {"n": 1}, lock="team:stalled")
    await _kill_mid_job(app_database_url, tmp_path / "running")
    assert await statuses(runner, "test.stall") == [("doing", 0)]
    if follow_up:
        await runner.defer("test.stall", {"n": 2}, lock="team:stalled")
        await work(runner)
        assert runs == [], "stuck behind the dead job's lock"

    await asyncio.sleep(1.5)  # the dead worker's last heartbeat is now stale
    assert len(await runner.retry_stalled(after_seconds=1)) == 1
    await work(runner)
    if follow_up:
        assert runs == [2]
        assert await statuses(runner, "test.stall") == [("failed", 1), ("succeeded", 1)]
    else:
        assert runs == [1]
        assert await statuses(runner, "test.stall") == [("succeeded", 2)]
    rows = await runner.app.connector.execute_query_all_async(
        "SELECT id FROM procrastinate_jobs WHERE lock = 'team:stalled' AND status = 'doing'"
    )
    assert rows == [], "the lock is free"
