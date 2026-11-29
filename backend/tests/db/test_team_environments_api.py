"""/api/team-environments over HTTP on a real database, as the app role: who may see and act,
and that every action reaches the orchestrator and the audit log (PROV-03, OPS-01, OPS-02)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

import pytest
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted, seed_team

MANAGER = "mira.manager@example.org"
OUTSIDER = "olly@example.org"


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness


def database(auth: AuthHarness) -> Database:
    db: Database = auth.app.state.database
    return db


def with_web_address(reconcilers: Sequence[Scripted]) -> list[Scripted]:
    """Every registered part has a row, so the orchestrator must run each: the web address
    (E07.S4) succeeds here, it isn't what these tests are about."""
    if any(r.part == "web_address" for r in reconcilers):
        return list(reconcilers)
    return [*reconcilers, Scripted("web_address", ("namespace",))]


def attach(auth: AuthHarness, *reconcilers: Scripted) -> Orchestrator:
    """Run an orchestrator with scripted parts in the app (the lifespan leaves it off)."""
    orch = Orchestrator(
        database(auth),
        RecordingRunner(),
        with_web_address(reconcilers),
        OrchestratorSettings(orchestrator_max_attempts=1),
        clock=Clock(),
    )
    orch.install()
    auth.app.state.orchestrator = orch
    service.set_local_orchestrator(orch)
    return orch


@pytest.fixture(autouse=True)
def _no_local_orchestrator() -> Iterator[None]:
    yield
    service.set_local_orchestrator(None)


async def signed_in_manager(auth: AuthHarness, event_id: uuid.UUID) -> AuthHarness:
    await auth.sign_in(MANAGER)
    async with database(auth).session() as db:
        user = await find_user_by_email(db, MANAGER)
        assert user is not None
        await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=event_id)
        await db.commit()
    return auth


async def call(client: AuthHarness, method: str, url: str, json: Any = None) -> Response:
    return await client.client.request(
        method, url, json=json, headers={"X-CSRF-Token": client.csrf}
    )


def code(response: Response, status: int) -> str:
    assert response.status_code == status, response.text
    return str(response.json()["detail"]["code"])


async def test_manager_provisions_retries_and_reprovisions(auth: AuthHarness) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db, name="Lumen")
    ns = Scripted("namespace")
    dbp = Scripted("database", ("namespace",), fail_teams={"Lumen": 1})
    orch = attach(auth, ns, dbp)
    client = await signed_in_manager(auth, event_id)

    listing = (await call(client, "GET", f"/api/team-environments/events/{event_id}")).json()
    assert listing["provisioning_enabled"] is True
    assert listing["environments"] == []
    assert listing["approved_without_environment"] == [
        {"team_id": str(team_id), "team_name": "Lumen"}
    ]

    started = await call(client, "POST", f"/api/team-environments/teams/{team_id}/provision")
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "approved"
    # Every registered part gets a row (web_address: E07.S4); this test scripts two of them.
    assert [p["part"] for p in started.json()["parts"]] == ["namespace", "database", "web_address"]

    await orch.reconcile_team(team_id)  # the job; max 1 attempt, so the database fails
    listing = (await call(client, "GET", f"/api/team-environments/events/{event_id}")).json()
    env = listing["environments"][0]
    assert env["state"] == "failed"
    assert env["state_label"] == "Needs attention"
    assert env["last_error"] == "database broke for Lumen"
    parts = {p["part"]: p for p in env["parts"]}
    assert parts["namespace"]["state"] == "succeeded"
    assert parts["database"]["state"] == "failed"
    assert parts["database"]["title"] == "Database"
    assert env["database_size"]["limit_mb"] == 1024

    dbp.fail_teams.clear()  # the teams database server is back

    retried = await call(
        client, "POST", f"/api/team-environments/teams/{team_id}/retry", {"part": "database"}
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["state"] == "provisioning"
    await orch.reconcile_team(team_id)

    # The web app's sendJson posts an empty body with a JSON content type.
    again = await client.client.post(
        f"/api/team-environments/teams/{team_id}/retry",
        headers={"X-CSRF-Token": client.csrf, "Content-Type": "application/json"},
    )
    assert code(again, 409) == "nothing_to_retry"

    re = await call(
        client, "POST", f"/api/team-environments/teams/{team_id}/parts/database/reprovision"
    )
    assert re.status_code == 200, re.text
    assert re.json()["state"] == "awaiting_repo"
    assert (
        code(
            await call(
                client, "POST", f"/api/team-environments/teams/{team_id}/parts/nope/reprovision"
            ),
            404,
        )
        == "unknown_part"
    )

    async with database(auth).session() as db:
        rows = (
            await db.execute(
                text(
                    "SELECT action, actor_type FROM audit_events WHERE team_id = :t"
                    " AND action LIKE 'team_environment.%' ORDER BY at, id"
                ),
                {"t": team_id},
            )
        ).all()
    by_user = [a for a, actor in rows if actor == "user"]
    assert by_user == [
        "team_environment.provisioning_requested",
        "team_environment.retry_requested",
        "team_environment.reprovision_requested",
    ]


async def test_only_event_managers(auth: AuthHarness) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db)
    attach(auth, Scripted("namespace"))
    await auth.sign_in(OUTSIDER)
    assert (
        code(await call(auth, "GET", f"/api/team-environments/events/{event_id}"), 403)
        == "forbidden"
    )
    for url in (
        f"/api/team-environments/teams/{team_id}/provision",
        f"/api/team-environments/teams/{team_id}/retry",
        f"/api/team-environments/teams/{uuid.uuid4()}/provision",
    ):
        assert code(await call(auth, "POST", url), 404) == "not_found"


async def test_signed_out_and_csrf(auth: AuthHarness) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db)
    response = await auth.client.get(f"/api/team-environments/events/{event_id}")
    assert response.status_code == 401
    client = await signed_in_manager(auth, event_id)
    no_token = await client.client.post(f"/api/team-environments/teams/{team_id}/provision")
    assert code(no_token, 403) == "csrf_failed"


async def test_provisioning_off_is_explained(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db)
    client = await signed_in_manager(auth, event_id)
    assert auth.app.state.orchestrator is None  # never in the API outside local and test
    monkeypatch.setenv("PATHCREATORS_ORCHESTRATOR_REQUESTS_ENABLED", "false")
    get_settings.cache_clear()
    listing = (await call(client, "GET", f"/api/team-environments/events/{event_id}")).json()
    assert listing["provisioning_enabled"] is False
    response = await call(client, "POST", f"/api/team-environments/teams/{team_id}/provision")
    assert code(response, 503) == "provisioning_off"
    assert "Provisioning isn't running" in response.json()["detail"]["message"]


async def test_requests_are_recorded_for_the_worker(auth: AuthHarness) -> None:
    """Without an orchestrator in the API (as in every cluster), a click only records the
    request; the worker's sweep finds and carries it out."""
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db)
    client = await signed_in_manager(auth, event_id)
    started = await call(client, "POST", f"/api/team-environments/teams/{team_id}/provision")
    assert started.status_code == 200, started.text
    assert started.json()["state"] == "approved"
    worker = Orchestrator(
        database(auth),
        RecordingRunner(),
        with_web_address([Scripted("namespace"), Scripted("database", ("namespace",))]),
        OrchestratorSettings(),
        clock=Clock(),
    )
    assert await worker.sweep() == [team_id]
    await worker.reconcile_team(team_id)
    listing = (await call(client, "GET", f"/api/team-environments/events/{event_id}")).json()
    assert listing["environments"][0]["state"] == "awaiting_repo"


async def test_maintenance_is_a_job_not_a_request(auth: AuthHarness) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db)
    dbp = Scripted("database", ("namespace",))
    orch = attach(auth, Scripted("namespace"), dbp)
    client = await signed_in_manager(auth, event_id)
    url = f"/api/team-environments/teams/{team_id}/database/maintenance"
    await call(client, "POST", f"/api/team-environments/teams/{team_id}/provision")
    early = await call(client, "POST", url, {"action": "cleanup"})
    assert code(early, 409) == "database_not_ready"
    await orch.reconcile_team(team_id)

    queued = await call(client, "POST", url, {"action": "cleanup"})
    assert queued.status_code == 200, queued.text
    assert queued.json()["database_size"]["maintenance_pending"] == "cleanup"
    assert dbp.maintained == []  # nothing ran inside the request
    await orch.reconcile_team(team_id)  # the job
    assert dbp.maintained == [(str(team_id), "cleanup")]
    listing = (await call(client, "GET", f"/api/team-environments/events/{event_id}")).json()
    size = listing["environments"][0]["database_size"]
    assert size["maintenance_pending"] is None
    assert size["state"] == "cleanup"
    assert (await call(client, "POST", url, {"action": "drop"})).status_code == 422


async def test_console_actions_wait_for_a_running_job(auth: AuthHarness) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db)
    orch = attach(
        auth, Scripted("namespace", fail_teams={"Lumen": -1}), Scripted("database", ("namespace",))
    )
    client = await signed_in_manager(auth, event_id)
    await call(client, "POST", f"/api/team-environments/teams/{team_id}/provision")
    await orch.reconcile_team(team_id)
    async with orch.team_lock(team_id) as got:  # the job holds the team
        assert got
        busy = await call(client, "POST", f"/api/team-environments/teams/{team_id}/retry")
        assert code(busy, 409) == "busy"
    ok = await call(client, "POST", f"/api/team-environments/teams/{team_id}/retry")
    assert ok.status_code == 200, ok.text


async def test_unapproved_team_cannot_be_provisioned(auth: AuthHarness) -> None:
    async with database(auth).session() as db:
        event_id, team_id = await seed_team(db, status="pending")
    attach(auth, Scripted("namespace"))
    client = await signed_in_manager(auth, event_id)
    response = await call(client, "POST", f"/api/team-environments/teams/{team_id}/provision")
    assert code(response, 409) == "team_not_approved"
