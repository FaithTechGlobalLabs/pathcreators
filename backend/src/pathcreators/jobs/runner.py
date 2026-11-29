"""``JobRunner`` on Procrastinate (implementation-plan §3.2): jobs live in Postgres.

The orchestrator's ``JobRunner`` interface (``orchestrator/framework/runner.py``) maps one to
one onto Procrastinate:

=====================================  ==================================================
``JobRunner``                           here
=====================================  ==================================================
``register(name, handler)``             ``app.task(name=name)`` around ``handler``
``register(..., every=s)``              ``app.periodic(cron=every_to_cron(s))``
``defer(name, payload, lock, run_at)``  ``configure_task(name, lock=lock,
                                        queueing_lock=lock, schedule_at=run_at)``
``start()`` / ``stop()``                ``app.run_worker_async`` as a task / cancel it
=====================================  ==================================================

* **lock**: jobs with the same lock never run at the same time (and run in order). The
  queueing lock keeps at most one *waiting* job per lock; deferring again while one waits
  keeps that job and moves it to the earlier of the two times, like ``InProcessRunner``.
* **Retries**: ``register(..., retry=Retry(...))`` retries a failed run with exponential
  backoff (``base * 2^attempt``, capped), up to ``max_attempts`` runs in all. Without it a
  failed run is logged and dropped: the orchestrator keeps its own per-part attempts and
  backoff in the database (PROV-02), so its jobs register without a retry.
* **Time limit**: every run is cut off after ``timeout`` seconds (a ``TimeoutError``, so it
  counts as a failure and is retried if the job retries).
* **Stalled jobs**: a worker killed mid-run (an upgrade, OOM, a lost node) leaves its job in
  ``doing``, and the job's lock would block every later job with that lock. Procrastinate
  3.12 detects them by **heartbeat**: each worker writes one every
  ``HEARTBEAT_SECONDS``; a job is stalled when its worker's heartbeat is older than
  ``STALLED_AFTER_SECONDS`` (or the worker row is gone: a starting worker prunes workers
  silent for longer than that). ``retry_stalled`` puts such jobs back to ``todo`` (which
  frees the lock); the worker calls it at start-up and every minute (``jobs.retry_stalled``).
* **Shutdown**: on SIGTERM the worker stops fetching and gives running jobs
  ``shutdown_grace`` seconds (``PATHCREATORS_JOBS_SHUTDOWN_GRACE_SECONDS``, 20); then they are
  cancelled. A job that retries is retried; every job here is safe to run again from the
  start (the orchestrator re-derives its work from the database, the outbox has leases, the
  reminders have claims). The chart's ``terminationGracePeriodSeconds`` is longer than the
  grace, so this always happens before the kubelet's SIGKILL.
* **Metrics**: every run is timed and counted (``pathcreators_job_runs_total{job_name,
  outcome}``, ``_duration_seconds``, ``_last_success_timestamp_seconds``), and
  ``queue_depth`` feeds ``pathcreators_job_queue_depth{queue}``.

Procrastinate's tables live in their own Postgres schema, ``procrastinate`` (migration
``b3d1f0a7c2e4``), so they never mix with the app's models; every connection here sets
``search_path`` to it.

The API uses the same class without handlers, only to ``defer`` (``api/jobs.py``).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from procrastinate import App, PsycopgConnector
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.jobs import Job
from procrastinate.retry import BaseRetryStrategy, RetryDecision
from sqlalchemy.engine import make_url

from pathcreators.observability.metrics import JobMetrics, declare, declare_jobs, track_job

log = structlog.get_logger(__name__)

SCHEMA = "procrastinate"
DEFAULT_QUEUE = "default"
PERIODIC_KWARG = "timestamp"
"""Procrastinate passes the scheduled time to periodic tasks; payloads never carry it."""

HEARTBEAT_SECONDS = 10.0
STALLED_AFTER_SECONDS = 60.0
"""Six missed heartbeats: well past a busy event loop, well short of a long outage."""

JobHandler = Callable[[dict[str, Any]], Awaitable[None]]


class UnknownJobError(KeyError):
    pass


# --- connection --------------------------------------------------------------------------

_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


def psycopg_kwargs(database_url: str, *, application_name: str) -> dict[str, Any]:
    """libpq connection keywords for the app's ``database_url`` (an asyncpg SQLAlchemy URL).
    asyncpg's ``ssl=require`` becomes libpq's ``sslmode=require``; ``search_path`` is the
    Procrastinate schema."""
    url = make_url(database_url)
    kwargs: dict[str, Any] = {
        "host": url.host,
        "port": url.port or 5432,
        "dbname": url.database,
        "user": url.username,
        "password": url.password,
        "application_name": application_name,
        "options": f"-c search_path={SCHEMA}",
    }
    query = {k: (v if isinstance(v, str) else v[-1]) for k, v in url.query.items()}
    ssl = query.get("sslmode") or query.get("ssl")
    if ssl is not None:
        mode = {"true": "require", "false": "disable"}.get(ssl.lower(), ssl.lower())
        if mode not in _SSL_MODES:
            raise ValueError(f"database_url has an ssl setting libpq doesn't know: {ssl!r}")
        kwargs["sslmode"] = mode
    for key in ("sslrootcert", "sslcert", "sslkey"):
        if key in query:
            kwargs[key] = query[key]
    return {k: v for k, v in kwargs.items() if v is not None}


# --- schedules and retries -----------------------------------------------------------------


def every_to_cron(seconds: float) -> str:
    """A cron expression that fires every ``seconds``. It must divide a minute, an hour or a
    day evenly (Procrastinate schedules with cron, not intervals); anything else is refused
    at start-up rather than silently drifting."""
    s = int(seconds)
    if s != seconds or s <= 0:
        raise ValueError(f"every={seconds!r}: use a whole number of seconds")
    if s < 60 and 60 % s == 0:
        return f"* * * * * */{s}"  # the sixth field is seconds
    if s % 60 == 0:
        minutes = s // 60
        if minutes < 60 and 60 % minutes == 0:
            return f"*/{minutes} * * * *"
        if minutes % 60 == 0:
            hours = minutes // 60
            if hours < 24 and 24 % hours == 0:
                return f"0 */{hours} * * *"
            if hours == 24:
                return "0 0 * * *"
    raise ValueError(
        f"every={seconds!r}: pick an interval that divides a minute, an hour or a day "
        "(for example 10, 60, 300, 3600 or 86400 seconds)"
    )


@dataclass(frozen=True)
class Retry:
    """Retry a failed run after ``base_seconds * 2^(run - 1)`` (capped at ``max_seconds``), up
    to ``max_attempts`` runs in all."""

    max_attempts: int = 5
    base_seconds: float = 5.0
    max_seconds: float = 600.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_seconds < 0 or self.max_seconds < self.base_seconds:
            raise ValueError("need 0 <= base_seconds <= max_seconds")

    def delay(self, failed_runs: int) -> float:
        return min(self.max_seconds, self.base_seconds * 2.0 ** max(0, failed_runs - 1))


class _RetryStrategy(BaseRetryStrategy):
    def __init__(self, name: str, retry: Retry) -> None:
        self.name = name
        self.retry = retry

    def get_retry_decision(self, *, exception: BaseException, job: Job) -> RetryDecision | None:
        failed_runs = job.attempts + 1  # Procrastinate counts the runs *before* this one
        if failed_runs >= self.retry.max_attempts:
            log.error(
                "jobs.gave_up",
                job_name=self.name,
                attempts=failed_runs,
                error=type(exception).__name__,
            )
            return None
        delay = self.retry.delay(failed_runs)
        log.warning(
            "jobs.retrying",
            job_name=self.name,
            attempt=failed_runs,
            retry_in_seconds=delay,
            error=type(exception).__name__,
        )
        return RetryDecision(retry_in={"seconds": round(delay)})


# --- the runner ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RegisteredJob:
    name: str
    every: float | None
    retry: Retry | None
    timeout: float | None
    periodic_lock: bool = True


class ProcrastinateRunner:
    """``JobRunner`` on Procrastinate (see the module docstring)."""

    def __init__(
        self,
        app: App,
        *,
        concurrency: int = 8,
        default_timeout: float | None = 1200.0,
        worker_name: str = "pathcreators-worker",
        shutdown_grace: float = 20.0,
    ) -> None:
        self.app = app
        self.shutdown_grace = shutdown_grace
        self.concurrency = concurrency
        self.default_timeout = default_timeout
        self.worker_name = worker_name
        self._jobs: dict[str, RegisteredJob] = {}
        self._handlers: dict[str, JobHandler] = {}
        self._worker_task: asyncio.Task[None] | None = None
        self._opened = False

    @classmethod
    def for_database(
        cls,
        database_url: str,
        *,
        application_name: str,
        pool_size: int = 10,
        concurrency: int = 8,
        default_timeout: float | None = 1200.0,
        worker_name: str = "pathcreators-worker",
        shutdown_grace: float = 20.0,
    ) -> ProcrastinateRunner:
        connector = PsycopgConnector(
            conninfo="",
            kwargs=psycopg_kwargs(database_url, application_name=application_name),
            min_size=1,
            max_size=pool_size,
        )
        return cls(
            App(connector=connector),
            concurrency=concurrency,
            default_timeout=default_timeout,
            worker_name=worker_name,
            shutdown_grace=shutdown_grace,
        )

    # --- JobRunner ----------------------------------------------------------------------

    def register(
        self,
        name: str,
        handler: JobHandler,
        *,
        every: float | None = None,
        retry: Retry | None = None,
        timeout: float | None = None,
        periodic_lock: bool = True,
    ) -> None:
        """``periodic_lock=False``: periodic runs keep one waiting job but may overlap (for
        the job that frees stalled locks, which must never wait behind one)."""
        if name in self._jobs:
            raise ValueError(f"job {name!r} is already registered")
        cron = every_to_cron(every) if every is not None else None
        limit = timeout if timeout is not None else self.default_timeout
        self._jobs[name] = RegisteredJob(name, every, retry, limit, periodic_lock)
        self._handlers[name] = handler
        task = self.app.task(
            name=name,
            queue=DEFAULT_QUEUE,
            retry=_RetryStrategy(name, retry) if retry is not None else False,
        )(self._task_function(name, handler, limit, periodic=cron is not None))
        if cron is not None:
            # One waiting run at a time, and never two at once (lock): a slow run delays the
            # next one instead of piling them up.
            self.app.periodic(
                cron=cron,
                periodic_id=name,
                queueing_lock=f"periodic:{name}",
                lock=f"periodic:{name}" if periodic_lock else None,
            )(task)
        declare_jobs(name)

    async def defer(
        self,
        name: str,
        payload: dict[str, Any] | None = None,
        *,
        lock: str | None = None,
        run_at: datetime | None = None,
    ) -> None:
        if self._jobs and name not in self._jobs:
            raise UnknownJobError(name)
        options: dict[str, Any] = {}
        if lock is not None:
            options.update(lock=lock, queueing_lock=lock)
        if run_at is not None:
            options["schedule_at"] = run_at
        deferrer = self.app.configure_task(name, allow_unknown=True, **options)
        try:
            await deferrer.defer_async(**(payload or {}))
        except AlreadyEnqueued:
            await self._bring_forward(lock, run_at)

    async def start(self) -> None:
        """Run the worker in this process until ``stop``."""
        if self._worker_task is not None:
            return
        await self.open()
        self._worker_task = asyncio.create_task(
            self.app.run_worker_async(
                name=self.worker_name,
                concurrency=self.concurrency,
                install_signal_handlers=False,
                wait=True,
                listen_notify=True,
                shutdown_graceful_timeout=self.shutdown_grace,
                update_heartbeat_interval=HEARTBEAT_SECONDS,
                stalled_worker_timeout=STALLED_AFTER_SECONDS,
                # Keep failed jobs (the job log); successful ones go after a day (cleanup).
                delete_jobs="never",
            ),
            name="jobs-worker",
        )
        log.info("jobs.runner_started", runner="procrastinate", jobs=sorted(self._jobs))

    async def stop(self) -> None:
        """Stop taking jobs, let running ones finish (Procrastinate's graceful stop)."""
        task, self._worker_task = self._worker_task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        log.info("jobs.runner_stopped")

    # --- lifecycle and helpers ----------------------------------------------------------

    async def open(self) -> None:
        if not self._opened:
            await self.app.open_async()
            self._opened = True

    async def close(self) -> None:
        await self.stop()
        if self._opened:
            await self.app.close_async()
            self._opened = False

    @property
    def worker_task(self) -> asyncio.Task[None] | None:
        return self._worker_task

    def registered(self) -> list[RegisteredJob]:
        return [self._jobs[n] for n in sorted(self._jobs)]

    async def run_now(self, name: str, payload: dict[str, Any] | None = None) -> None:
        """Run a registered job in this process, now, without the queue (``jobs run``)."""
        if name not in self._handlers:
            raise UnknownJobError(name)
        job = self._jobs[name]
        with track_job(name):
            async with asyncio.timeout(job.timeout):
                await self._handlers[name](dict(payload or {}))

    async def run_until_idle(self) -> None:
        """Run every job that is due, then return (tests, ``jobs work --once``)."""
        await self.open()
        await self.app.run_worker_async(
            name=self.worker_name,
            concurrency=self.concurrency,
            install_signal_handlers=False,
            wait=False,
            listen_notify=False,
        )

    async def queue_depth(self) -> dict[str, int]:
        """Jobs due now and waiting, per queue."""
        rows = await self.app.connector.execute_query_all_async(
            "SELECT queue_name, count(*) AS waiting FROM procrastinate_jobs "
            "WHERE status = 'todo' AND (scheduled_at IS NULL OR scheduled_at <= now()) "
            "GROUP BY queue_name"
        )
        return {str(r["queue_name"]): int(r["waiting"]) for r in rows}

    async def report_queue_depth(self) -> None:
        depth = await self.queue_depth()
        gauge = JobMetrics().queue_depth
        declare(gauge, {"queue": DEFAULT_QUEUE})
        for queue in sorted({DEFAULT_QUEUE, *depth}):
            gauge.labels(queue).set(depth.get(queue, 0))

    async def retry_stalled(self, *, after_seconds: float = STALLED_AFTER_SECONDS) -> list[int]:
        """Put jobs whose worker stopped sending heartbeats back to ``todo`` (freeing their
        lock), due now. Returns their ids."""
        stalled = list(
            await self.app.job_manager.get_stalled_jobs(seconds_since_heartbeat=after_seconds)
        )
        retried = []
        for job in stalled:
            if job.id is None:  # pragma: no cover - rows always have ids
                continue
            await self.app.job_manager.retry_job_by_id_async(
                job_id=job.id, retry_at=datetime.now(UTC)
            )
            retried.append(job.id)
            log.warning(
                "jobs.stalled_retried", job_name=job.task_name, job_id=job.id, lock=job.lock
            )
        return retried

    async def delete_old_jobs(self, *, hours: int) -> None:
        """Forget succeeded jobs finished more than ``hours`` ago (failed ones stay)."""
        await self.app.job_manager.delete_old_jobs(nb_hours=hours)

    async def _bring_forward(self, lock: str | None, run_at: datetime | None) -> None:
        """A job with this queueing lock already waits: make it due at the earlier time."""
        if lock is None:  # pragma: no cover - AlreadyEnqueued needs a queueing lock
            return
        await self.app.connector.execute_query_async(
            "UPDATE procrastinate_jobs SET scheduled_at = %(at)s "
            "WHERE queueing_lock = %(lock)s AND status = 'todo' AND scheduled_at IS NOT NULL "
            "AND (CAST(%(at)s AS timestamptz) IS NULL OR scheduled_at > %(at)s)",
            at=run_at,
            lock=lock,
        )

    def _task_function(
        self, name: str, handler: JobHandler, timeout: float | None, *, periodic: bool
    ) -> Callable[..., Awaitable[None]]:
        async def run(**payload: Any) -> None:
            if periodic:
                payload.pop(PERIODIC_KWARG, None)
            with track_job(name):
                async with asyncio.timeout(timeout):
                    await handler(payload)

        run.__name__ = run.__qualname__ = name.replace(".", "_").replace("-", "_")
        return run
