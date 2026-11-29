"""The worker end to end, on a real database (E05.S3 T1): the API approves a team and only
queues ``outbox.dispatch``; the Procrastinate worker dispatches it, the orchestrator hosted on
the same runner builds the environment (scripted parts) up to ``awaiting_repo``; withdrawing
removes it. The cluster version of the same flow ran on local staging (the story report)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators import outbox
from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.jobs.builtin import enqueue_dispatch
from pathcreators.jobs.health import HealthServer
from pathcreators.jobs.runner import ProcrastinateRunner
from pathcreators.jobs.worker import running_worker
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.state.models import TeamEnvironment
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._orchestrator_support import Scripted
from tests.db.test_teams_api import People, _db, make_event, ok, register

MANAGER = "sam.manager@example.org"
LEADER = "lena.leader@example.org"


@pytest.fixture(autouse=True)
def _no_local_orchestrator() -> Iterator[None]:
    yield
    service.set_local_orchestrator(None)
    outbox.set_dispatch_trigger(None)


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    engine = create_async_engine(migrated_database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE procrastinate.procrastinate_jobs CASCADE"))
        await conn.execute(text("TRUNCATE outbox_events CASCADE"))
    await engine.dispose()
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(
        migrated_database_url,
        monkeypatch,
        app=app,
        # As the chart sets them wherever a worker runs.
        PATHCREATORS_JOBS_OUTBOX_VIA_WORKER="true",
        PATHCREATORS_OUTBOX_IN_PROCESS_RETRY="false",
        PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP="false",
        PATHCREATORS_DATABASE_URL=app_database_url,
    ) as harness:
        yield harness


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


async def env_state(database: Database, team_id: str) -> str | None:
    async with database.session() as db:
        env = (
            await db.scalars(
                select(TeamEnvironment).where(TeamEnvironment.team_id == uuid.UUID(team_id))
            )
        ).one_or_none()
        return None if env is None else env.state


async def wait_for(database: Database, team_id: str, state: str | None) -> None:
    async with asyncio.timeout(30):
        while await env_state(database, team_id) != state:  # noqa: ASYNC110 - polling the DB
            await asyncio.sleep(0.2)


async def test_approval_reaches_awaiting_repo_through_the_worker_and_withdrawal_removes(
    auth: AuthHarness, people: People, app_database_url: str
) -> None:
    assert auth.app.state.job_queue is not None, "the API queues dispatch for the worker"
    api_db = await _db(auth)
    worker_db = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert worker_db is not None
    runner = ProcrastinateRunner.for_database(
        app_database_url, application_name="pytest-worker", pool_size=4
    )
    parts = [Scripted("namespace"), Scripted("database", ("namespace",))]
    orchestrator = Orchestrator(worker_db, runner, parts, OrchestratorSettings())
    orchestrator.install()
    service.set_local_orchestrator(orchestrator)
    try:
        event_id = await make_event(auth)
        leader = await people(LEADER)
        team_id = (await register(leader, event_id))["id"]
        manager = await people(MANAGER)
        async with api_db.session() as db:
            user = await find_user_by_email(db, MANAGER)
            assert user is not None
            await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=uuid.UUID(event_id))
            await db.commit()

        # The worker (in another "process": its own database and runner) owns dispatch.
        outbox.set_dispatch_trigger(None)
        async with running_worker(worker_db, runner):
            health = HealthServer(
                lambda: runner.worker_task is not None and not runner.worker_task.done(),
                host="127.0.0.1",
                port=0,
            )
            await health.start()
            reader, writer = await asyncio.open_connection("127.0.0.1", health.port)
            writer.write(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")
            assert (await reader.read()).startswith(b"HTTP/1.1 200")
            writer.close()
            await writer.wait_closed()
            await health.stop()

            # The API process: its trigger only queues (api/jobs.py).
            outbox.set_dispatch_trigger(enqueue_dispatch(auth.app.state.job_queue))
            await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
            await wait_for(worker_db, team_id, "awaiting_repo")

            await ok(leader, "POST", f"/api/teams/{team_id}/withdraw")
            await wait_for(worker_db, team_id, None)
        assert parts[1].torn_down, "the database part was torn down"
    finally:
        await worker_db.dispose()
