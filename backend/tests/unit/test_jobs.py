"""Units of the worker (E05.S3 T1) and the reminder schedule (T4): schedules, backoff,
connection settings, the health endpoint, the job registry and the migration's SQL split."""

from __future__ import annotations

import asyncio
import importlib.util
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from procrastinate.jobs import Job
from pydantic import ValidationError

from pathcreators.domain.intake_summary.reminders import reminder_due
from pathcreators.domain.intake_summary.service import next_reminder_at
from pathcreators.domain.intake_summary.settings import IntakeReminderSettings
from pathcreators.jobs.health import HealthServer
from pathcreators.jobs.registry import (
    DuplicateJobError,
    JobContext,
    JobRegistry,
    JobSpec,
    job_registry,
    load_jobs,
)
from pathcreators.jobs.runner import Retry, _RetryStrategy, every_to_cron, psycopg_kwargs

MIGRATIONS = Path(__file__).parents[2] / "src/pathcreators/db/migrations/versions"


@pytest.mark.parametrize(
    ("seconds", "cron"),
    [
        (10, "* * * * * */10"),
        (60, "*/1 * * * *"),
        (300, "*/5 * * * *"),
        (3600, "0 */1 * * *"),
        (7200, "0 */2 * * *"),
        (86400, "0 0 * * *"),
    ],
)
def test_every_becomes_a_cron_schedule(seconds: int, cron: str) -> None:
    assert every_to_cron(seconds) == cron


@pytest.mark.parametrize("seconds", [0, 7, 90, 1.5, 5400, 7 * 3600])
def test_intervals_that_drift_are_refused(seconds: float) -> None:
    with pytest.raises(ValueError, match="every="):
        every_to_cron(seconds)


def test_backoff_doubles_and_is_capped() -> None:
    retry = Retry(max_attempts=10, base_seconds=5, max_seconds=60)
    assert [retry.delay(n) for n in range(1, 7)] == [5, 10, 20, 40, 60, 60]
    with pytest.raises(ValueError, match="max_attempts"):
        Retry(max_attempts=0)


def _job(attempts: int) -> Job:
    return Job(
        id=1, queue="default", lock=None, queueing_lock=None, task_name="t", attempts=attempts
    )


def test_the_retry_strategy_stops_after_max_attempts() -> None:
    strategy = _RetryStrategy("t", Retry(max_attempts=3, base_seconds=5))
    first = strategy.get_retry_decision(exception=RuntimeError(), job=_job(0))
    second = strategy.get_retry_decision(exception=RuntimeError(), job=_job(1))
    assert first is not None
    assert first.retry_at is not None
    assert second is not None
    assert second.retry_at is not None
    now = datetime.now(UTC)
    assert timedelta(seconds=4) < first.retry_at - now <= timedelta(seconds=5)
    assert timedelta(seconds=9) < second.retry_at - now <= timedelta(seconds=10)
    assert strategy.get_retry_decision(exception=RuntimeError(), job=_job(2)) is None


def test_psycopg_settings_come_from_the_asyncpg_url() -> None:
    password = f"{secrets.token_hex(8)}@"  # generated; "@" proves it is URL-decoded
    kwargs = psycopg_kwargs(
        f"postgresql+asyncpg://app:{quote(password)}@db.internal:25060/pathcreators?ssl=require",
        application_name="worker",
    )
    assert kwargs == {
        "host": "db.internal",
        "port": 25060,
        "dbname": "pathcreators",
        "user": "app",
        "password": password,
        "application_name": "worker",
        "options": "-c search_path=procrastinate",
        "sslmode": "require",
    }
    plain = psycopg_kwargs("postgresql+asyncpg://a@localhost/db", application_name="api")
    assert plain["port"] == 5432
    assert "sslmode" not in plain
    with pytest.raises(ValueError, match="ssl"):
        psycopg_kwargs("postgresql+asyncpg://a@h/db?ssl=maybe", application_name="x")


async def _get(port: int, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    data = await reader.read()
    writer.close()
    await writer.wait_closed()
    return data


async def test_the_health_endpoint_follows_the_job_loop() -> None:
    alive = {"ok": True}
    server = HealthServer(lambda: alive["ok"], host="127.0.0.1", port=0)
    await server.start()
    try:
        ok = await _get(server.port, b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")
        assert ok.startswith(b"HTTP/1.1 200")
        assert (await _get(server.port, b"GET /other HTTP/1.1\r\n\r\n")).startswith(b"HTTP/1.1 404")
        assert (await _get(server.port, b"POST /healthz HTTP/1.1\r\n\r\n")).startswith(
            b"HTTP/1.1 404"
        )
        alive["ok"] = False
        down = await _get(server.port, b"GET /healthz?x=1 HTTP/1.1\r\n\r\n")
        assert down.startswith(b"HTTP/1.1 503")
    finally:
        await server.stop()


def test_two_jobs_with_one_name_fail_loudly() -> None:
    registry = JobRegistry()

    async def a(ctx: JobContext, payload: dict[str, Any]) -> None: ...

    async def b(ctx: JobContext, payload: dict[str, Any]) -> None: ...

    registry.add(JobSpec("x", a))
    registry.add(JobSpec("x", a))  # importing a module twice is fine
    with pytest.raises(DuplicateJobError):
        registry.add(JobSpec("x", b))


def test_feature_jobs_are_discovered() -> None:
    load_jobs(force=True)
    names = {s.name: s for s in job_registry.specs()}
    assert {"outbox.dispatch", "auth.purge_expired", "jobs.cleanup", "intake.reminders"} <= set(
        names
    )
    assert names["intake.reminders"].every == 3600
    assert names["intake.reminders"].retry is not None
    assert names["outbox.dispatch"].every == 60


def test_reminder_days_are_validated_and_sorted() -> None:
    assert IntakeReminderSettings().intake_reminder_days_before == [7, 2]
    assert IntakeReminderSettings(
        intake_reminder_days_before=[2, 10, 2]
    ).intake_reminder_days_before == [10, 2]
    for bad in ([], [0], [90]):
        with pytest.raises(ValidationError):
            IntakeReminderSettings(intake_reminder_days_before=bad)


def test_the_reminder_due_is_the_latest_whose_moment_passed() -> None:
    starts = datetime(2026, 12, 12, 18, 0, tzinfo=UTC)
    days = [7, 2]
    assert reminder_due(starts, days, starts - timedelta(days=8)) is None
    assert reminder_due(starts, days, starts - timedelta(days=7)) == 7
    assert reminder_due(starts, days, starts - timedelta(days=3)) == 7
    assert reminder_due(starts, days, starts - timedelta(days=2)) == 2
    assert reminder_due(starts, days, starts - timedelta(minutes=1)) == 2
    assert reminder_due(starts, days, starts) is None
    settings = IntakeReminderSettings()
    assert next_reminder_at(starts, settings, starts - timedelta(days=9)) == starts - timedelta(
        days=7
    )
    assert next_reminder_at(starts, settings, starts - timedelta(days=1)) is None
    off = IntakeReminderSettings(intake_reminders_enabled=False)
    assert next_reminder_at(starts, off, starts - timedelta(days=9)) is None


def test_the_vendored_procrastinate_schema_splits_into_statements() -> None:
    path = next(MIGRATIONS.glob("*_b3d1f0a7c2e4_*.py"))
    spec = importlib.util.spec_from_file_location("job_queue_migration", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("job_queue_migration", module)
    spec.loader.exec_module(module)
    statements = module.split_statements(module.SCHEMA_SQL.read_text())
    assert len(statements) > 40
    assert all(s.rstrip().endswith(";") for s in statements)
    assert sum(s.startswith("CREATE TABLE") for s in statements) == 4
    with pytest.raises(RuntimeError, match="ends inside"):
        module.split_statements("CREATE FUNCTION f() AS $$ BEGIN")


def test_reminder_days_are_counted_in_the_events_time_zone() -> None:
    from pathcreators.domain.intake_summary.service import reminder_moment

    # Beirut leaves summer time on Sunday 25 October 2026: a Saturday 31 October 18:00 event's
    # 7-day reminder is Saturday 24 October at 18:00 local, which is UTC+3, not UTC+2.
    starts = datetime(2026, 10, 31, 16, 0, tzinfo=UTC)  # 18:00 in Beirut (UTC+2)
    assert reminder_moment(starts, "Asia/Beirut", 7) == datetime(2026, 10, 24, 15, 0, tzinfo=UTC)
    assert reminder_moment(starts, "UTC", 7) == datetime(2026, 10, 24, 16, 0, tzinfo=UTC)
    half_past = datetime(2026, 10, 24, 15, 30, tzinfo=UTC)
    assert reminder_due(starts, [7, 2], half_past, "Asia/Beirut") == 7
    assert reminder_due(starts, [7, 2], half_past) is None


def test_the_health_endpoint_binds_loopback_outside_a_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathcreators.jobs.settings import JobsSettings

    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert JobsSettings().jobs_health_host == "127.0.0.1"
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.43.0.1")
    assert JobsSettings().jobs_health_host == "0.0.0.0"  # noqa: S104 - the pod IP
    monkeypatch.setenv("PATHCREATORS_JOBS_HEALTH_PORT", "59396")
    assert JobsSettings().jobs_health_port == 59396


def test_the_stalled_job_check_never_waits_behind_a_lock() -> None:
    load_jobs(force=True)
    spec = {s.name: s for s in job_registry.specs()}["jobs.retry_stalled"]
    assert spec.every == 60
    assert spec.periodic_lock is False
