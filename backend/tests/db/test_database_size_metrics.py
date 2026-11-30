"""Each team database's size against its limit, as metrics (E07.S5 T2: DATA-03, OPS-04).

The real size job (``DatabaseReconciler.check_sizes``) on a real platform database and a real
Postgres 16 standing in for the teams server (the ``admin`` fixture: not a superuser, like
DigitalOcean's doadmin). The sweep measures every provisioned database once, records it, and
exports ``pathcreators_team_quota_used_ratio{quota="database_size"}``: nothing measures twice.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.integrations.teams_database import TeamsDatabaseAdmin, TeamsDatabaseSettings
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.database import (
    NEAR_SIZE_JOB,
    SIZE_JOB,
    DatabaseReconciler,
)
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from tests.db._auth_support import truncate
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted, seed_team
from tests.db.test_teams_database import admin

__all__ = ["admin"]

METRIC = "pathcreators_team_quota_used_ratio"
MB = 1024 * 1024


@pytest.fixture
async def database(migrated_database_url: str, app_database_url: str) -> AsyncIterator[Database]:
    await truncate(migrated_database_url)
    db = Database(create_async_engine(app_database_url))
    yield db
    await db.dispose()


@pytest.fixture(autouse=True)
def _no_local_orchestrator() -> Iterator[None]:
    yield
    service.set_local_orchestrator(None)


def ratio(event: str, team: str) -> float | None:
    return REGISTRY.get_sample_value(
        METRIC, {"event": event, "team": team, "quota": "database_size"}
    )


async def test_the_size_job_reports_each_database_against_its_limit(
    database: Database, admin: TeamsDatabaseAdmin
) -> None:
    settings = OrchestratorSettings(
        orchestrator_namespace_prefix="pc-e07s5-", orchestrator_database_prefix="pc_e07s5_"
    )
    orch = Orchestrator(
        database,
        RecordingRunner(),
        [Scripted("namespace"), Scripted("database", ("namespace",))],
        settings,
        clock=Clock(),
    )
    orch.install()
    teams: dict[str, uuid.UUID] = {}
    async with database.session() as s:
        event_id, teams["Lumen"] = await seed_team(s, name="Lumen")
        for name in ("Orbit", "Nova"):
            _, teams[name] = await seed_team(s, event_id=event_id, name=name)
        for team_id in teams.values():
            await orch.request_provisioning(s, team_id)
    for team_id in teams.values():
        await orch.reconcile_team(team_id)

    async with database.session() as s:
        envs = {
            name: (
                await s.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team_id))
            ).one()
            for name, team_id in teams.items()
        }
        event = str(event_id)
    names = {name: env.database_name for name, env in envs.items()}
    team_ids = {name: str(team_id) for name, team_id in teams.items()}
    for name in names.values():
        await admin.provision(database=name, role=name, password=uuid.uuid4().hex)
    try:
        size = await admin.size_bytes(names["Lumen"])
        assert size is not None
        size_mb = size / MB  # an empty database is about 7.5 MB
        limits = {
            "Lumen": int(size_mb / 0.5),  # about half full
            "Orbit": int(size_mb / 0.85),  # 80 % or more: near the limit
            "Nova": int(size_mb),  # over it (by less than 20 %: read-only, not stopped)
        }
        async with database.session() as s:
            for name, limit in limits.items():
                await s.execute(
                    update(TeamEnvironment)
                    .where(TeamEnvironment.team_id == teams[name])
                    .values(database_size_limit_mb=limit)
                )
            await s.commit()

        reconciler = DatabaseReconciler(api=None, admin=admin, settings=TeamsDatabaseSettings())
        await reconciler.check_sizes(orch)

        async with database.session() as s:
            rows = {
                env.team_id: env
                for env in (
                    await s.scalars(
                        select(TeamEnvironment).execution_options(populate_existing=True)
                    )
                ).all()
            }
        states = {name: rows[teams[name]].database_size_state for name in teams}
        assert states == {"Lumen": "ok", "Orbit": "near_limit", "Nova": "read_only"}
        for name, limit in limits.items():
            recorded = rows[teams[name]].database_size_bytes
            assert recorded is not None
            value = ratio(event, team_ids[name])
            assert value == pytest.approx(recorded / (limit * MB)), name
        assert 0.4 < (ratio(event, team_ids["Lumen"]) or 0) < 0.8
        assert 0.8 <= (ratio(event, team_ids["Orbit"]) or 0) < 1
        assert (ratio(event, team_ids["Nova"]) or 0) >= 1

        # R-04: databases near or over their limit are also checked on a much shorter timer.
        jobs = {job.name: job.every for job in reconciler.periodic}
        assert jobs == {SIZE_JOB: 60.0, NEAR_SIZE_JOB: 15.0}
        checked = {name: rows[teams[name]].database_size_checked_at for name in teams}
        orch.clock.advance(15)  # type: ignore[attr-defined]
        await reconciler.check_near_sizes(orch)
        async with database.session() as s:
            again = {
                env.team_id: env.database_size_checked_at
                for env in (
                    await s.scalars(
                        select(TeamEnvironment).execution_options(populate_existing=True)
                    )
                ).all()
            }
        assert again[teams["Lumen"]] == checked["Lumen"]  # half full: the full sweep only
        assert again[teams["Orbit"]] != checked["Orbit"]
        assert again[teams["Nova"]] != checked["Nova"]

        # A team whose database is gone loses its series on the next sweep; the rest stay.
        async with database.session() as s:
            await s.execute(
                delete(TeamEnvironmentPart).where(
                    TeamEnvironmentPart.environment_id == envs["Nova"].id
                )
            )
            await s.commit()
        await reconciler.check_sizes(orch)
        assert ratio(event, team_ids["Nova"]) is None
        assert ratio(event, team_ids["Lumen"]) is not None
    finally:
        for name in names.values():
            await admin.drop(database=name, role=name)
