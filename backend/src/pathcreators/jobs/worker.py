"""The worker process (``docker/entrypoint.sh worker``, ``python -m pathcreators.jobs``).

It runs Procrastinate's job loop with every registered job:

* the platform's own (``builtin.py``): outbox dispatch, the expired-session purge, job-table
  cleanup;
* every feature's ``jobs.py`` (``registry.py``), such as the intake reminders;
* the provisioning **orchestrator** when ``PATHCREATORS_ORCHESTRATOR_ENABLED`` is on (only
  here: the worker alone holds the cluster and teams-database credentials). It is hosted with
  ``start_orchestrator`` on this runner, so its reconcile jobs, sweep and size check are
  Procrastinate jobs too.

It also becomes the outbox's dispatch trigger in this process, drains the outbox once at
start-up, serves ``/healthz`` on ``PORT`` and Prometheus metrics on ``metrics_port``, and
reports the queue depth. SIGTERM stops taking jobs and lets running ones finish.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import socket
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import structlog

from pathcreators import __version__
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.jobs.builtin import OUTBOX_JOB, enqueue_dispatch
from pathcreators.jobs.health import HealthServer
from pathcreators.jobs.registry import JobContext, install_jobs, load_jobs
from pathcreators.jobs.runner import ProcrastinateRunner
from pathcreators.jobs.settings import JobsSettings
from pathcreators.observability.errors import init_sentry
from pathcreators.observability.logging import configure_logging
from pathcreators.observability.metrics import start_metrics_server
from pathcreators.observability.settings import ObservabilitySettings
from pathcreators.orchestrator.framework.lifespan import start_orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.outbox import set_dispatch_trigger
from pathcreators.settings import Settings, check_deployment, get_settings

log = structlog.get_logger(__name__)


class WorkerConfigError(RuntimeError):
    pass


def build_runner(database_url: str, settings: JobsSettings) -> ProcrastinateRunner:
    return ProcrastinateRunner.for_database(
        database_url,
        application_name="pathcreators-worker",
        pool_size=settings.jobs_pool_size,
        concurrency=settings.jobs_concurrency,
        default_timeout=settings.jobs_timeout_seconds,
        worker_name=f"worker-{socket.gethostname()}",
        shutdown_grace=settings.jobs_shutdown_grace_seconds,
    )


@asynccontextmanager
async def running_worker(
    database: Database,
    runner: ProcrastinateRunner,
    *,
    orchestrator: OrchestratorSettings | None = None,
) -> AsyncIterator[ProcrastinateRunner]:
    """Register every job (and the orchestrator, if given) on ``runner``, take over outbox
    dispatch, start the job loop and drain the outbox once. Undoes it all on exit."""
    load_jobs()
    async with AsyncExitStack() as stack:
        install_jobs(runner, JobContext(database, runner))
        if orchestrator is not None and orchestrator.orchestrator_enabled:
            await stack.enter_async_context(start_orchestrator(database, runner, orchestrator))
        set_dispatch_trigger(enqueue_dispatch(runner))
        stack.callback(set_dispatch_trigger, None)
        stack.push_async_callback(runner.close)
        await runner.open()
        # Jobs a worker killed mid-run left in "doing" (and the locks they hold) come back
        # now rather than at the first periodic check.
        await runner.retry_stalled()
        await runner.start()
        # Events left behind while no worker ran are not stranded until the next change.
        await runner.defer(OUTBOX_JOB, lock=OUTBOX_JOB)
        yield runner


async def _report_queue_depth(runner: ProcrastinateRunner, every: float) -> None:
    while True:
        try:
            await runner.report_queue_depth()
        except Exception as exc:  # the database blipped; the next round reports again
            log.warning("jobs.queue_depth_failed", error=type(exc).__name__)
        await asyncio.sleep(every)


async def serve(stop: asyncio.Event) -> None:
    core = get_settings(Settings)
    check_deployment(core)
    observability = get_settings(ObservabilitySettings)
    init_sentry(observability, environment=core.environment.value, component="worker")
    if observability.metrics_port is not None:
        start_metrics_server(observability.metrics_port)
    db_settings = get_settings(DatabaseSettings)
    database = Database.from_settings(db_settings)
    if database is None or db_settings.database_url is None:
        raise WorkerConfigError("database_url is not set. Run `just init-secrets` (local).")
    settings = get_settings(JobsSettings)
    orchestrator = get_settings(OrchestratorSettings)
    runner = build_runner(db_settings.database_url.get_secret_value(), settings)
    health = HealthServer(
        lambda: runner.worker_task is not None and not runner.worker_task.done(),
        host=settings.jobs_health_host,
        port=settings.jobs_health_port,
    )
    log.info(
        "worker.start",
        environment=core.environment.value,
        version=__version__,
        orchestrator=orchestrator.orchestrator_enabled,
    )
    try:
        async with running_worker(database, runner, orchestrator=orchestrator):
            await health.start()
            depth = asyncio.create_task(
                _report_queue_depth(runner, settings.jobs_queue_depth_seconds)
            )
            worker_task = runner.worker_task
            assert worker_task is not None  # noqa: S101 - running_worker started it
            stopping = asyncio.create_task(stop.wait())
            await asyncio.wait({worker_task, stopping}, return_when=asyncio.FIRST_COMPLETED)
            if worker_task.done() and not stop.is_set():
                log.error("worker.loop_stopped", error=repr(worker_task.exception()))
            for task in (depth, stopping):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
    finally:
        await health.stop()
        await database.dispose()
        log.info("worker.stop")


def main() -> int:
    core = get_settings(Settings)
    configure_logging(core.log_level, json=core.json_logs)

    async def run() -> int:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        try:
            await serve(stop)
        except WorkerConfigError as exc:
            log.error("worker.config_error", error=str(exc))
            return 2
        return 0

    return asyncio.run(run())
