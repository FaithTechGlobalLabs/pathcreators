"""E13.S2 demo: team work is kept or retired per the close policy (D-10, CLS-02, M-9).

Close an event, move one repository to its leader, download a database copy, fast-forward the
timers, see the app removed and the database dropped, and read a clean close report.

* GitHub: the fake GitHub over HTTP with real git repositories, talked to by the real githubkit
  client (``tests/fakes/github``).
* The teams database server: the test's Postgres 16, with a non-superuser admin like
  DigitalOcean's ``doadmin``; the copy is a real ``pg_dump``, restored here to check it.
* The cluster: the real namespace reconciler on the in-memory Kubernetes API (the real cluster
  version of the app removal is ``tests/db/k8s/test_close_policy_k8s.py``).
* The close itself is E13.S1's ``close_due_events`` (cut-off, ``event.access_closed``).
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import secrets
import shutil
import subprocess
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from pathcreators import outbox
from pathcreators.gateway.window.close import close_due_events
from pathcreators.integrations.kubernetes import ObjectRef
from pathcreators.integrations.teams_database import (
    RoleSettings,
    TeamsDatabaseAdmin,
    TeamsDatabaseSettings,
)
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.close_policy import (
    AppRemove,
    DatabaseDrop,
    DatabaseDump,
    RepoArchive,
    RepoOfferEnd,
    RepoTransfer,
    _GitHub,
)
from pathcreators.orchestrator.reconcilers.database import DatabaseReconciler
from pathcreators.orchestrator.state.models import TeamClose
from pathcreators.settings import get_settings
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import LocalDumpStore
from tests.db._auth_support import AuthHarness
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    LEADER,
    MAYA,
    SAM,
    STRANGER,
    auth,
    people,
)
from tests.db.test_team_repository import (  # noqa: F401 - pytest fixtures
    World,
    gh,
    make_world,
    quiet_outbox,
)
from tests.db.test_teams_api import People, _db, ok, problem, register, send
from tests.fakes.github import FakeGitHub


def plain(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def require_client(tool: str, server_major: int) -> None:
    """Stop at once, with the fix, if ``tool`` is missing or older than the server: otherwise
    the close only retries its dump step and the demo fails far from the cause."""
    found = shutil.which(tool)
    version = (
        subprocess.run([found, "--version"], capture_output=True, text=True, check=False).stdout  # noqa: S603
        if found
        else ""
    )
    match = re.search(r"\(PostgreSQL\) (\d+)", version)
    if match is None or int(match.group(1)) < server_major:
        pytest.fail(
            f"needs {tool} {server_major} or newer on PATH (found: {version.strip() or 'none'})."
            f" On macOS: brew install postgresql@{server_major} and put"
            f" $(brew --prefix postgresql@{server_major})/bin first on PATH."
        )


@pytest.fixture
async def teams_admin_url(database_url: str) -> AsyncIterator[str]:
    """A non-superuser admin with CREATEROLE and CREATEDB on the teams server stand-in."""
    name, password = f"pc_e13s2_admin_{uuid.uuid4().hex[:8]}", secrets.token_hex(16)
    root = await asyncpg.connect(plain(database_url))
    try:
        server_major = int(await root.fetchval("SHOW server_version_num")) // 10000
        for tool in ("pg_dump", "pg_restore"):
            require_client(tool, server_major)
        await root.execute(
            f"CREATE ROLE \"{name}\" LOGIN CREATEROLE CREATEDB PASSWORD '{password}'"
        )
    finally:
        await root.close()
    yield (
        make_url(database_url)
        .set(drivername="postgresql", username=name, password=password, database="postgres")
        .render_as_string(hide_password=False)
    )
    root = await asyncpg.connect(plain(database_url))
    try:
        for row in await root.fetch(
            "SELECT datname FROM pg_database WHERE datdba = (SELECT oid FROM pg_roles"
            " WHERE rolname = $1)",
            name,
        ):
            await root.execute(f'DROP DATABASE "{row["datname"]}" WITH (FORCE)')
        for row in await root.fetch(
            "SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid"
            " WHERE m.member = (SELECT oid FROM pg_roles WHERE rolname = $1)",
            name,
        ):  # team roles the admin made and a failed test left behind
            await root.execute(f'DROP ROLE IF EXISTS "{row["rolname"]}"')
        await root.execute(f'DROP OWNED BY "{name}"')
        await root.execute(f'DROP ROLE "{name}"')
    finally:
        await root.close()


@pytest.fixture
async def world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[World]:
    async for w in make_world(auth, people, gh, monkeypatch):
        yield w


async def database_exists(admin: TeamsDatabaseAdmin, name: str) -> bool:
    async with admin.connect() as conn:
        return bool(await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name))


async def test_demo_close_transfer_download_and_a_clean_report(
    world: World, teams_admin_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, fake = world, world.gh
    team_id = uuid.UUID(w.team_id)
    database = await _db(w.auth)

    # Before: the team created its repository; its app has written to its database.
    assert (await w.create()).status_code == 200
    await w.run_job()
    env = await w.env()
    assert env.state == "ready"
    admin = TeamsDatabaseAdmin(teams_admin_url, role_settings=RoleSettings(connection_limit=3))
    password = secrets.token_hex(16)
    await admin.prepare_server([])
    await admin.provision(database=env.database_name, role=env.database_name, password=password)
    team_url = make_url(teams_admin_url).set(
        username=env.database_name, password=password, database=env.database_name
    )
    conn = await asyncpg.connect(team_url.render_as_string(hide_password=False))
    try:
        await conn.execute("CREATE TABLE visits (id serial PRIMARY KEY, note text)")
        await conn.execute("INSERT INTO visits (note) VALUES ('judging night')")
    finally:
        await conn.close()

    # The worker's orchestrator, with the real database part and the close policy's steps.
    monkeypatch.setenv("PATHCREATORS_TEAM_CLOSE_DUMP_DIR", str(tmp_path / "dumps"))  # the API's
    # Copies are encrypted with the credential store's master key (generated for the test).
    monkeypatch.setenv(
        "PATHCREATORS_CREDENTIALS_MASTER_KEY", base64.b64encode(os.urandom(32)).decode()
    )
    get_settings.cache_clear()
    store = LocalDumpStore(tmp_path / "dumps")
    clock = Clock(now=datetime.now(UTC))
    github = _GitHub(w.github, fake.org)
    db_settings = TeamsDatabaseSettings(teams_database_admin_url=SecretStr(teams_admin_url))
    close_settings = TeamCloseSettings(team_close_dump_dir=str(tmp_path / "dumps"))
    orch = Orchestrator(
        database,
        RecordingRunner(),
        [
            w.orch.by_part["namespace"],
            DatabaseReconciler(api=w.k8s, admin=admin, settings=db_settings),
            Scripted("web_address", ("namespace",)),
            w.repo_part,
        ],
        OrchestratorSettings(),
        clock=clock,
        close_steps=[
            RepoArchive(github),
            RepoTransfer(github, close_settings),
            RepoOfferEnd(github),
            DatabaseDump(store, close_settings, db_settings),
            AppRemove(),
            DatabaseDrop(store),
        ],
    )
    orch.install()
    assert await w.k8s.get(ObjectRef("v1", "Namespace", env.namespace)) is not None

    # 1. Close the event: its AI window closed two hours ago, past the token grace period.
    async with database.session() as s:
        await s.execute(
            text(
                "UPDATE events SET starts_at = starts_at - interval '2 days 7 hours',"
                " ends_at = ends_at - interval '2 days 7 hours',"
                " build_starts_at = build_starts_at - interval '2 days 7 hours',"
                " window_opens_at = window_opens_at - interval '2 days 7 hours',"
                " window_closes_at = window_closes_at - interval '2 days 7 hours' WHERE id = :e"
            ),
            {"e": uuid.UUID(w.event_id)},
        )
        await s.commit()
    closed = await close_due_events(
        database, now=clock.now, grace=timedelta(hours=1), lookback=timedelta(hours=72)
    )
    assert closed.newly_closed == 1
    await outbox.drain(database)  # event.access_closed reaches the orchestrator's subscriber
    assert team_id in await orch.sweep()
    await orch.reconcile_team(team_id)

    env = await w.env()
    assert env.state == "closed"
    repo_name = (await w.repo_row()).name
    fake_repo = fake.state.get_repo(fake.org, repo_name)
    assert fake_repo.archived  # read-only for every collaborator
    page = await ok(await w.as_(LEADER), "GET", f"/api/team-close/teams/{team_id}")
    assert page["closed"] is True
    assert page["repository"]["state"] == "archived"
    assert page["repository"]["can_request_transfer"] is True
    assert page["app"]["state"] == "live"
    assert page["database"]["state"] == "ready"
    assert page["database"]["can_download"] is True
    assert (await ok(await w.as_(MAYA), "GET", f"/api/team-close/teams/{team_id}"))["repository"][
        "can_request_transfer"
    ] is False
    stranger = await send(await w.as_(STRANGER), "GET", f"/api/team-close/teams/{team_id}")
    problem(stranger, 404, "not_found")

    # 2. Transfer the repository to the leader's own GitHub account. Every member is emailed and
    #    may cancel for 24 hours; Maya does, the leader asks again, and the move runs after the
    #    notice.
    transfer = f"/api/team-close/teams/{team_id}/transfer"
    maya_asks = await send(await w.as_(MAYA), "POST", transfer)
    problem(maya_asks, 403, "not_leader")
    w.auth.outbox.clear()
    asked = await ok(await w.as_(LEADER), "POST", transfer)
    assert asked["repository"]["state"] == "transfer_requested"
    assert asked["repository"]["transfer_notice_until"] is not None
    notices = {m.to: m for m in w.auth.outbox}
    assert set(notices) >= {LEADER, MAYA}  # every member, the leader included
    assert "lena-leads" in notices[MAYA].subject
    assert "cancel it on your team page" in notices[MAYA].text
    maya_view = await ok(await w.as_(MAYA), "GET", f"/api/team-close/teams/{team_id}")
    assert maya_view["repository"]["can_cancel_transfer"] is True
    cancelled = await ok(await w.as_(MAYA), "POST", f"{transfer}/cancel")
    assert cancelled["repository"]["state"] == "archived"
    assert cancelled["repository"]["last_transfer_problem"].startswith("The move was cancelled")
    clock.now = datetime.now(UTC) + timedelta(hours=25)  # the worker's clock, past the notice
    await orch.reconcile_team(team_id)
    assert fake.state.get_repo(fake.org, repo_name).archived  # cancelled: nothing moved
    await ok(await w.as_(LEADER), "POST", transfer)
    clock.now = datetime.now(UTC)
    await orch.reconcile_team(team_id)  # still inside the new notice
    assert fake.state.get_repo(fake.org, repo_name).archived
    clock.now = datetime.now(UTC) + timedelta(hours=24, seconds=5)
    await orch.reconcile_team(team_id)
    moved = fake.state.get_repo("lena-leads", repo_name)
    assert moved.id == fake_repo.id
    assert not moved.archived
    page = await ok(await w.as_(LEADER), "GET", f"/api/team-close/teams/{team_id}")
    assert page["repository"]["state"] == "transferred"
    assert page["repository"]["transferred_url"].endswith(f"/lena-leads/{repo_name}")

    # 3. Download the database copy: a link for this member only, valid for minutes, once. The
    #    copy is encrypted at rest and decrypted as it streams.
    stored = list((tmp_path / "dumps").rglob("*.dump"))
    assert len(stored) == 1
    assert b"PGDMP" not in stored[0].read_bytes()  # ciphertext on disk
    maya = await w.as_(MAYA)
    link = await ok(maya, "POST", f"/api/team-close/teams/{team_id}/database-download")
    assert link["url"].startswith("/api/team-close/downloads/")
    assert link["filename"].endswith("-database.dump")
    # Someone else holding the link gets nothing (and doesn't use it up).
    lena = await w.as_(LEADER)
    problem(await lena.client.get(link["url"]), 404, "not_found")
    problem(await maya.client.get(link["url"] + "x"), 404, "not_found")
    got = await maya.client.get(link["url"])
    assert got.status_code == 200, got.text
    assert got.headers["cache-control"] == "no-store"
    assert "attachment" in got.headers["content-disposition"]
    assert got.content.startswith(b"PGDMP")  # pg_dump's custom format
    problem(await maya.client.get(link["url"]), 404, "not_found")  # single use
    copy = tmp_path / "copy.dump"
    copy.write_bytes(got.content)
    # The copy restores: load it into a scratch database and read the row back.
    scratch = f"pc_e13s2_restore_{uuid.uuid4().hex[:8]}"
    async with admin.connect() as c:
        await c.execute(f'CREATE DATABASE "{scratch}"')
    restored = make_url(teams_admin_url).set(database=scratch).render_as_string(hide_password=False)
    listing = await asyncio.to_thread(
        subprocess.run, ["pg_restore", "--list", str(copy)], capture_output=True, text=True
    )
    assert "TABLE public visits" in listing.stdout
    psql = await asyncio.to_thread(
        subprocess.run,
        ["pg_restore", "--no-owner", "--exit-on-error", "--dbname", restored, str(copy)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert psql.returncode == 0, psql.stderr
    check = await asyncpg.connect(restored)
    try:
        assert await check.fetchval("SELECT note FROM visits") == "judging night"
    finally:
        await check.close()
        async with admin.connect() as c:
            await c.execute(f'DROP DATABASE "{scratch}" WITH (FORCE)')

    # 4. Fast-forward 14 days: the app is removed (namespace, route, everything in it).
    clock.advance(timedelta(days=13).total_seconds())  # 14 days after the event ended
    assert team_id in await orch.sweep()
    await orch.reconcile_team(team_id)
    assert await w.k8s.get(ObjectRef("v1", "Namespace", env.namespace)) is None
    page = await ok(await w.as_(LEADER), "GET", f"/api/team-close/teams/{team_id}")
    assert page["app"]["state"] == "removed"
    assert page["database"]["state"] == "ready"  # a fresh copy, taken once the app was gone
    assert await database_exists(admin, env.database_name)

    # ... and at 30 days the database is dropped and its copy deleted.
    clock.advance(timedelta(days=16).total_seconds())
    assert team_id in await orch.sweep()
    await orch.reconcile_team(team_id)
    assert not await database_exists(admin, env.database_name)
    assert list((tmp_path / "dumps").rglob("*.dump")) == []
    gone = await send(maya, "POST", f"/api/team-close/teams/{team_id}/database-download")
    problem(gone, 404, "no_copy")
    env = await w.env()
    assert env.state == "archived"  # §6.2: Closed --> Archived, the close policy applied

    # 6. The close report: every team handled, nothing failed.
    manager = await w.as_(SAM)
    report = await ok(manager, "GET", f"/api/team-close/events/{w.event_id}/report")
    assert report["clean"] is True
    assert report["summary"]["teams"] == 1
    assert report["summary"]["finished"] == 1
    [row] = report["teams"]
    assert (row["repository"], row["transferred_to"], row["app"], row["database"]) == (
        "transferred",
        "lena-leads",
        "removed",
        "deleted",
    )
    assert row["errors"] == []
    assert {s["step"]: s["state"] for s in row["steps"]} == {
        "repo_archive": "succeeded",
        "repo_transfer": "succeeded",
        "repo_offer_end": "skipped",
        "database_dump": "succeeded",
        "app_remove": "succeeded",
        "database_drop": "succeeded",
    }
    csv_response = await manager.client.get(f"/api/team-close/events/{w.event_id}/report.csv")
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    lines = csv_response.text.splitlines()
    assert lines[1].endswith(",archived,transferred,lena-leads,removed,deleted,yes,")
    problem(
        await send(await w.as_(MAYA), "GET", f"/api/team-close/events/{w.event_id}/report"),
        404,
        "not_found",
    )
    async with database.session() as s:
        close = (await s.scalars(select(TeamClose).where(TeamClose.team_id == team_id))).one()
        actions = (
            (
                await s.execute(
                    text("SELECT action FROM audit_events WHERE team_id = :t ORDER BY seq"),
                    {"t": team_id},
                )
            )
            .scalars()
            .all()
        )
    assert close.finished_at is not None
    for action in (
        "team_environment.closed",
        "team_close.started",
        "team_close.transfer_requested",
        "team_close.database_downloaded",
        "team_close.step_done",
        "team_close.finished",
    ):
        assert action in actions, action


async def test_who_may_cancel_a_transfer_through_the_api(world: World) -> None:
    """Members and the event's managers may cancel a requested move; a stranger and a member
    of another team at the same event get the same "not found" as for a team that isn't
    there."""
    w, fake = world, world.gh
    team_id = uuid.UUID(w.team_id)
    database = await _db(w.auth)
    assert (await w.create()).status_code == 200
    await w.run_job()
    other = await register(await w.as_(STRANGER), w.event_id, name="Kindle")  # another team
    async with database.session() as s:
        await s.execute(
            text(
                "UPDATE events SET starts_at = starts_at - interval '2 days 7 hours',"
                " ends_at = ends_at - interval '2 days 7 hours',"
                " build_starts_at = build_starts_at - interval '2 days 7 hours',"
                " window_opens_at = window_opens_at - interval '2 days 7 hours',"
                " window_closes_at = window_closes_at - interval '2 days 7 hours' WHERE id = :e"
            ),
            {"e": uuid.UUID(w.event_id)},
        )
        await s.commit()
    clock = Clock(now=datetime.now(UTC))
    await close_due_events(
        database, now=clock.now, grace=timedelta(hours=1), lookback=timedelta(hours=72)
    )
    await outbox.drain(database)  # leave no event.access_closed for a later test
    orch = Orchestrator(
        database,
        RecordingRunner(),
        [w.orch.by_part[p] for p in ("namespace", "database", "web_address", "repository")],
        OrchestratorSettings(),
        clock=clock,
        close_steps=[RepoArchive(_GitHub(w.github, fake.org))],
    )
    await orch.reconcile_team(team_id)
    assert (await w.env()).state == "closed"

    transfer = f"/api/team-close/teams/{team_id}/transfer"
    await ok(await w.as_(LEADER), "POST", transfer)
    stranger = await w.as_(STRANGER)  # leads "Kindle", another team at the same event
    assert other["id"] != w.team_id
    problem(await send(stranger, "POST", f"{transfer}/cancel"), 404, "not_found")
    nobody = await w.people("passer-by@example.org")  # signed in, on no team at all
    problem(await send(nobody, "POST", f"{transfer}/cancel"), 404, "not_found")
    async with database.session() as s:
        outsider = await s.scalar(
            text(
                "SELECT count(*) FROM audit_events"
                " WHERE action = 'team_close.transfer_cancelled' AND team_id = :t"
            ),
            {"t": team_id},
        )
    assert outsider == 0

    manager = await w.as_(SAM)
    cancelled = await ok(manager, "POST", f"{transfer}/cancel")
    assert cancelled["repository"]["can_cancel_transfer"] is False
    assert cancelled["repository"]["last_transfer_problem"].startswith("The move was cancelled")
    async with database.session() as s:
        actor = await s.scalar(
            text(
                "SELECT u.email FROM audit_events a JOIN users u ON u.id = a.actor_user_id"
                " WHERE a.action = 'team_close.transfer_cancelled' AND a.team_id = :t"
            ),
            {"t": team_id},
        )
    assert actor == SAM
    report = await ok(manager, "GET", f"/api/team-close/events/{w.event_id}/report")
    [row] = [r for r in report["teams"] if r["team_id"] == w.team_id]
    assert row["transfer_notice_until"] is None
    problem(await send(manager, "POST", f"{transfer}/cancel"), 409, "nothing_to_cancel")
