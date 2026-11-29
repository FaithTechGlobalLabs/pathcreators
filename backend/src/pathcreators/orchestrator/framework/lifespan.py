"""Where the orchestrator runs.

The orchestrator holds the cluster and teams-database credentials, so it runs only in the
**worker** (E05.S3 builds an ``Orchestrator`` on its Procrastinate runner there, with
``start_orchestrator``). The internet-facing API never does: it only records requests
(``service.py``), and with ``orchestrator_enabled`` on outside local and test it refuses to
start. Locally and in tests the API may host it on an ``InProcessRunner``, for development.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.db.session import Database
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.close import discover_close_steps
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.reconciler import discover_reconcilers
from pathcreators.orchestrator.framework.runner import InProcessRunner, JobRunner
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.settings import Environment, Settings, get_settings

log = structlog.get_logger(__name__)

DEV_ENVIRONMENTS = frozenset({Environment.LOCAL, Environment.TEST})


class OrchestratorPlacementError(RuntimeError):
    pass


def check_api_placement(settings: OrchestratorSettings, core: Settings) -> None:
    """Refuse to run the orchestrator in the API process outside local and test."""
    if settings.orchestrator_enabled and core.environment not in DEV_ENVIRONMENTS:
        raise OrchestratorPlacementError(
            "PATHCREATORS_ORCHESTRATOR_ENABLED is on in the API process. The orchestrator "
            "runs only in the worker, which alone holds the cluster and teams-database "
            "credentials; turn it off for the api."
        )


@asynccontextmanager
async def start_orchestrator(
    database: Database, runner: JobRunner, settings: OrchestratorSettings
) -> AsyncIterator[Orchestrator]:
    """Build the orchestrator with every registered reconciler and close step, register its
    jobs on ``runner`` and make it this process's local orchestrator. The caller starts the
    runner."""
    orchestrator = Orchestrator(
        database,
        runner,
        discover_reconcilers(),
        settings,
        close_steps=discover_close_steps(),
        close_policy=get_settings(ClosePolicySettings),
    )
    orchestrator.install()
    service.set_local_orchestrator(orchestrator)
    log.info("orchestrator.started", parts=orchestrator.parts)
    try:
        yield orchestrator
    finally:
        service.set_local_orchestrator(None)


@asynccontextmanager
async def orchestrator_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """The API router's lifespan: off by default; only local and test may turn it on."""
    settings = get_settings(OrchestratorSettings)
    check_api_placement(settings, get_settings(Settings))
    database = getattr(app.state, "database", None)
    app.state.orchestrator = None
    if not settings.orchestrator_enabled or database is None:
        yield
        return
    runner = InProcessRunner(
        concurrency=settings.orchestrator_concurrency,
        job_timeout=settings.orchestrator_step_timeout_seconds * 4,
    )
    async with start_orchestrator(database, runner, settings) as orchestrator:
        await runner.start()
        app.state.orchestrator = orchestrator
        try:
            yield
        finally:
            await runner.stop()
            app.state.orchestrator = None
