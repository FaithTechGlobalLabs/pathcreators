"""E10.S2 on Postgres: two approved teams in one event, each with a builder token from the real
device flow, an environment, a repository and deploys. The collector reads both teams' logs and
the failing team's build output; the PathCreators MCP tools (``/design/mcp`` on the real
gateway app, its database-backed access pipeline) and the team page show each team only its
own, bounded and without secrets.
"""

from __future__ import annotations

import base64
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from asgi_lifespan import LifespanManager
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import select, text

from pathcreators.db.settings import DatabaseSettings
from pathcreators.deployments.models import Deployment
from pathcreators.domain.intake.models import Intake, TeamProject
from pathcreators.domain.teams.models import Membership
from pathcreators.domain.upstreams import StaticUpstreamSource
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.integrations.github import (
    GitHubUnavailableError,
    InMemoryGitHubClient,
    PermissionMissingError,
    RepoRef,
    WorkflowJob,
)
from pathcreators.integrations.github.memory import MemoryRepo
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.integrations.kubernetes.logs import ContainerLog, FakeTeamLogReader, PodState
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.settings import get_settings
from pathcreators.team_context import gateway_mcp
from pathcreators.team_context.collector import (
    BUILD_NO_PERMISSION,
    BUILD_NOT_AVAILABLE,
    BUILD_UNAVAILABLE,
    LOGS_UNCHECKED,
    Collector,
    TeamTarget,
)
from pathcreators.team_context.settings import TeamContextSettings
from pathcreators.team_context.snapshots import MemorySnapshotStore
from pathcreators.team_repos.models import TeamRepository
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, approved_team, auth, clock, sign_in_creator
from tests.db.test_metering_db import database_of
from tests.db.test_team_approval import manager_of
from tests.db.test_teams_api import (
    DANIEL,
    GRACE,
    MAYA,
    People,
    accept,
    join_link,
    ok,
    people,
    register,
    send,
    start_event_now,
)

__all__ = ["auth", "clock", "people"]

BASE = "http://gw.test"
ORG = "faithtech-local"
DB_PASSWORD = secrets.token_urlsafe(12) + "/pw@team"  # URL-encoding matters ("/", "@")
GH_TOKEN = "ghp_" + secrets.token_hex(18)
BREAK = "SyntaxError: invalid syntax (main.py, line 12)"
NEEDS = "I need large text and a quiet room"


async def call(app: Any, token: str, tool: str, args: dict[str, Any] | None = None) -> str:
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE,
            headers={"Authorization": f"Bearer {token}"},
        ) as client,
        streamable_http_client(f"{BASE}/design/mcp", http_client=client) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        result = await session.call_tool(tool, args or {})
        assert not result.isError, result
        return "\n".join(b.text for b in result.content if isinstance(b, types.TextContent))


async def list_tools(app: Any, token: str) -> list[str]:
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE,
            headers={"Authorization": f"Bearer {token}"},
        ) as client,
        streamable_http_client(f"{BASE}/design/mcp", http_client=client) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        return [t.name for t in (await session.list_tools()).tools]


@asynccontextmanager
async def gateway_on(
    url: str, store: MemorySnapshotStore, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Any]:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    monkeypatch.setattr(gateway_mcp, "store_for", lambda host: store)
    get_settings.cache_clear()
    app = create_gateway(
        upstreams=StaticUpstreamSource([]),
        credentials=StaticCredentialResolver({}),
        database_settings=DatabaseSettings(database_url=SecretStr(url)),
    )
    try:
        async with LifespanManager(app) as manager:
            yield manager.app
    finally:
        get_settings.cache_clear()


async def second_team(auth: AuthHarness, people: People, event_id: str) -> str:
    """Maya's team Ember in the same event: Grace builds with Claude Code; approved."""
    maya = await people(MAYA)
    team_id: str = (await register(maya, event_id, "Ember"))["id"]
    grace = await people(GRACE)
    assert (await accept(grace, await join_link(maya, team_id))).status_code == 200
    me = (await ok(grace, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(grace, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": True})
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    return team_id


async def environment(
    auth: AuthHarness, event_id: str, team_id: str, *, slug: str, repo_id: int
) -> str:
    """The team's environment (ready), repository and app address; returns the namespace."""
    team, event = uuid.UUID(team_id), uuid.UUID(event_id)
    namespace = f"team-{slug}-{team.hex[:8]}"
    async with database_of(auth).session() as db:
        env = (
            await db.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team))
        ).one_or_none()
        if env is None:
            env = TeamEnvironment(
                team_id=team,
                event_id=event,
                namespace=namespace,
                database_name=f"t_{slug}_{team.hex[:8]}",
            )
            db.add(env)
        env.state = "ready"
        env.namespace = namespace
        env.app_url = f"https://{slug}.bnb.apps.example.org"
        db.add(
            TeamRepository(
                team_id=team,
                event_id=event,
                name=f"bnb-{slug}",
                github_id=repo_id,
                full_name=f"{ORG}/bnb-{slug}",
                requested_at=datetime.now(UTC),
            )
        )
        await db.commit()
    return namespace


async def deploy(
    auth: AuthHarness,
    team_id: str,
    event_id: str,
    *,
    repo_id: int,
    run_id: int,
    status: str,
    sha: str,
    ago: int,
) -> uuid.UUID:
    started = datetime.now(UTC) - timedelta(minutes=ago)
    row = Deployment(
        team_id=uuid.UUID(team_id),
        event_id=uuid.UUID(event_id),
        repository_github_id=repo_id,
        commit_sha=sha,
        run_id=run_id,
        run_attempt=1,
        status=status,
        started_at=started,
        finished_at=started + timedelta(minutes=2),
        log_url=f"https://github.com/{ORG}/x/actions/runs/{run_id}/attempts/1",
    )
    async with database_of(auth).session() as db:
        db.add(row)
        await db.commit()
        return row.id


async def intake(auth: AuthHarness, team_id: str, skill: str, roles: list[str]) -> None:
    async with database_of(auth).session() as db:
        for m in (
            await db.scalars(select(Membership).where(Membership.team_id == uuid.UUID(team_id)))
        ).all():
            db.add(
                Intake(
                    membership_id=m.id,
                    skill_level=skill,
                    roles=roles,
                    needs=NEEDS,
                    github_username="secret-handle-x",
                )
            )
        await db.merge(
            TeamProject(team_id=uuid.UUID(team_id), summary="A food bank volunteer rota")
        )
        await db.commit()


async def test_team_context_end_to_end(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event_id, lumen = await approved_team(auth, people)
    ember = await second_team(auth, people, event_id)
    await start_event_now(auth, event_id)
    ns_lumen = await environment(auth, event_id, lumen, slug="lumen", repo_id=7001)
    ns_ember = await environment(auth, event_id, ember, slug="ember", repo_id=7002)
    await intake(auth, lumen, "never_built", ["design", "front_end"])

    # Lumen broke its build; Ember's last deploy went live.
    good = await deploy(
        auth, lumen, event_id, repo_id=7001, run_id=50, status="succeeded", sha="a" * 40, ago=30
    )
    broken = await deploy(
        auth, lumen, event_id, repo_id=7001, run_id=51, status="failed", sha="b" * 40, ago=5
    )
    await deploy(
        auth, ember, event_id, repo_id=7002, run_id=60, status="failed", sha="c" * 40, ago=20
    )
    await deploy(
        auth, ember, event_id, repo_id=7002, run_id=61, status="succeeded", sha="d" * 40, ago=3
    )

    github = InMemoryGitHubClient(org=ORG)
    for name, rid in (("bnb-lumen", 7001), ("bnb-ember", 7002)):
        url = f"https://github.local/{ORG}/{name}"
        github.repos[name] = MemoryRepo(RepoRef(ORG, name, rid, True, f"{url}.git", url))
    build_log = "\n".join(
        [
            *(f"2026-11-29T10:00:{i:02d}.0000000Z noise line {i}" for i in range(400)),
            "2026-11-29T10:01:00.0000000Z ##[group]Run deploy/deploy.sh",
            '2026-11-29T10:01:01.0000000Z   File "/srv/app/main.py", line 12',
            f"2026-11-29T10:01:01.0000000Z {BREAK}",
            f"2026-11-29T10:01:02.0000000Z export GITHUB_TOKEN={GH_TOKEN}",
            "2026-11-29T10:01:03.0000000Z ##[error]Process completed with exit code 1.",
            "2026-11-29T10:01:04.0000000Z ##[group]Run deploy/report.sh failure",
            *(f"2026-11-29T10:01:05.0000000Z post step {i}" for i in range(50)),
        ]
    )
    github.add_run(
        "bnb-lumen",
        51,
        1,
        [
            (
                WorkflowJob(
                    id=901,
                    name="deploy",
                    status="completed",
                    conclusion="failure",
                    failed_steps=("Build and deploy",),
                ),
                build_log,
            )
        ],
    )

    k8s = FakeKubernetesApi()
    k8s.objects[("v1", "Secret", ns_lumen, "team-db")] = {
        "data": {
            "PGPASSWORD": base64.b64encode(DB_PASSWORD.encode()).decode(),
            "database_url": base64.b64encode(
                f"postgresql://t_lumen:{DB_PASSWORD}@db:5432/t_lumen".encode()
            ).decode(),
            "PGPORT": base64.b64encode(b"5432").decode(),
        }
    }
    logs = FakeTeamLogReader()
    long_line = "x" * 5000
    logs.set(
        ns_lumen,
        [
            ContainerLog("web-1", "web", "booting\n" + long_line + "\n"),
            ContainerLog(
                "web-1",
                "web",
                "\x1b[31mTraceback (most recent call last):\x1b[0m\n"
                f"connecting with password {DB_PASSWORD}\n"
                f"DATABASE_URL=postgresql://t_lumen:{quote(DB_PASSWORD, safe='')}@db/t\n"
                f"{BREAK}\n",
                previous=True,
            ),
        ],
        [PodState("web-1", "Running", False, 3, "CrashLoopBackOff")],
    )
    logs.set(ns_ember, [ContainerLog("web-2", "web", "ember is serving on 8080\n")])
    store = MemorySnapshotStore()
    collector = Collector(
        sessions=database_of(auth).session,
        kubernetes=k8s,
        logs=logs,
        github=github,
        store=store,
        settings=TeamContextSettings(team_context_line_chars=200),
    )
    assert await collector.collect_all() == 2
    assert sorted(logs.calls) == sorted([ns_lumen, ns_ember])
    lumen_snap = store.items[uuid.UUID(lumen)]
    assert lumen_snap.build is not None
    assert lumen_snap.build.deployment_id == broken
    assert store.items[uuid.UUID(ember)].build is None, "Ember's latest deploy succeeded"

    # A second reading reuses the fetched build output (a finished run doesn't change).
    github.outage = "unreachable"
    await collector.collect_all()
    assert store.items[uuid.UUID(lumen)].build == lumen_snap.build
    github.outage = None

    daniel, grace = await people(DANIEL), await people(GRACE)
    async with auth.from_ip("192.0.2.10") as terminal:
        token_lumen = (await sign_in_creator(terminal.client, daniel, lumen, clock))["access_token"]
    async with auth.from_ip("192.0.2.11") as terminal:
        token_ember = (await sign_in_creator(terminal.client, grace, ember, clock))["access_token"]

    async with gateway_on(app_database_url, store, monkeypatch) as gw:
        tools = await list_tools(gw, token_lumen)
        assert {"team_profile", "app_url", "deploy_status", "app_logs"} <= set(tools)
        assert {"search_screens", "search_flows"} <= set(tools)

        # The demo: "why did my deploy fail?" answered from the real output.
        status = await call(gw, token_lumen, "deploy_status")
        assert "https://lumen.bnb.apps.example.org" in status
        assert "commit bbbbbbb, failed" in status
        assert "Live version: commit aaaaaaa" in status
        assert "Your address serves commit aaaaaaa." in status
        assert BREAK in status
        assert "failed step: Build and deploy" in status
        assert "##[error]Process completed with exit code 1." in status
        assert "noise line 10\n" not in status, "only the end of a long log"
        assert "post step 49" not in status, "the clean-up after the error is cut"
        assert GH_TOKEN not in status
        assert "[removed]" in status
        assert "2026-11-29T10:01" not in status, "GitHub's timestamps are dropped"

        logs_text = await call(gw, token_lumen, "app_logs")
        assert BREAK in logs_text
        assert "CrashLoopBackOff" in logs_text
        assert "(before its last restart)" in logs_text
        assert DB_PASSWORD not in logs_text
        assert "%2F" not in logs_text, "the URL-encoded password is removed too"
        assert "\x1b" not in logs_text
        assert "x" * 300 not in logs_text, "long lines are cut"
        assert "ember" not in logs_text.lower()

        short = await call(gw, token_lumen, "app_logs", {"lines": 1})
        assert "booting" not in short

        profile = await call(gw, token_lumen, "team_profile")
        assert "A food bank volunteer rota" in profile
        assert "never built 2" in profile
        assert "design 2" in profile
        assert NEEDS not in profile
        assert "secret-handle-x" not in profile
        assert "daniel" not in profile.lower()
        assert "lena" not in profile.lower()

        assert "https://lumen.bnb.apps.example.org" in await call(gw, token_lumen, "app_url")

        # Ember's token sees Ember only: no Lumen address, build output, logs or profile.
        for tool in ("deploy_status", "app_logs", "app_url", "team_profile"):
            seen = await call(gw, token_ember, tool, {"query": "team lumen please"})
            assert "lumen" not in seen.lower(), (tool, seen)
            assert BREAK not in seen
            assert DB_PASSWORD not in seen
        ember_status = await call(gw, token_ember, "deploy_status")
        assert "commit ddddddd, live" in ember_status
        assert "Your address serves commit ddddddd." in ember_status
        assert "Output of the failed run" not in ember_status

        # Claude, `creator deploy-status` and the status line read one view (E10.S4).
        async with auth.from_ip("192.0.2.12") as terminal:
            cli = await terminal.client.get(
                "/api/creator/deploys", headers={"Authorization": f"Bearer {token_lumen}"}
            )
        assert cli.status_code == 200, cli.text
        view = cli.json()
        assert f"commit {view['latest']['short_sha']}, failed" in status
        assert f"Your address serves commit {view['live']['short_sha']}." in status
        assert view["app_url"] in status

        # The same access rules as the AI gateway: a revoked token can't even connect.
        async with database_of(auth).session() as db:
            await db.execute(
                text("UPDATE builder_tokens SET revoked_at = now(), revoked_reason = 'signed_out'")
            )
            await db.commit()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gw),
            base_url=BASE,
            headers={"Authorization": f"Bearer {token_lumen}"},
        ) as client:
            refused = await client.post(
                "/design/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={"Accept": "application/json, text/event-stream"},
            )
        assert refused.status_code == 401

    # The team page shows the same, to members only.
    auth.app.state.team_context_store = store
    page = await ok(daniel, "GET", f"/api/team-context/teams/{lumen}")
    assert page["state"] == "failed"
    assert page["live_sha"] == "aaaaaaa"
    assert page["build"]["failed_steps"] == ["Build and deploy"]
    assert BREAK in page["build"]["text"]
    assert GH_TOKEN not in page["build"]["text"]
    assert page["app_logs"]["pods"][0]["reason"] == "CrashLoopBackOff"
    assert all(DB_PASSWORD not in b["text"] for b in page["app_logs"]["logs"])
    other = await send(grace, "GET", f"/api/team-context/teams/{lumen}")
    assert other.status_code == 404
    assert (await send(grace, "GET", f"/api/team-context/teams/{ember}")).status_code == 200
    _ = good


async def test_a_failed_deploy_before_its_log_is_fetched_says_so(
    auth: AuthHarness,
    people: People,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event_id, team = await approved_team(auth, people)
    await environment(auth, event_id, team, slug="lumen", repo_id=7101)
    await deploy(
        auth, team, event_id, repo_id=7101, run_id=70, status="failed", sha="e" * 40, ago=1
    )
    auth.app.state.team_context_store = MemorySnapshotStore()
    daniel = await people(DANIEL)
    page = await ok(daniel, "GET", f"/api/team-context/teams/{team}")
    assert page["build_pending"] is True
    assert page["build"] is None
    assert page["app_logs"]["collected_at"] is None


class CountingGitHub(InMemoryGitHubClient):
    """The in-memory GitHub, counting run lookups and failing on demand."""

    def __init__(self) -> None:
        super().__init__(org=ORG)
        self.lookups = 0
        self.refuse: Exception | None = None

    async def list_run_jobs(self, repo: str, run_id: int, attempt: int) -> list[WorkflowJob]:
        self.lookups += 1
        if self.refuse is not None:
            raise self.refuse
        return await super().list_run_jobs(repo, run_id, attempt)


async def test_build_output_waits_for_the_finished_run_and_backs_off(
    auth: AuthHarness, people: People
) -> None:
    """The deploy reported a failure while GitHub still shows the job running: nothing is
    kept, it stays pending, and it is kept once the job is complete with a log. GitHub errors
    back off; a missing permission pauses fetching; a log that never comes stops being pending."""
    event_id, team = await approved_team(auth, people)
    ns = await environment(auth, event_id, team, slug="lumen", repo_id=7201)
    broken = await deploy(
        auth, team, event_id, repo_id=7201, run_id=80, status="failed", sha="f" * 40, ago=1
    )
    github = CountingGitHub()
    url = f"https://github.local/{ORG}/bnb-lumen"
    github.repos["bnb-lumen"] = MemoryRepo(RepoRef(ORG, "bnb-lumen", 7201, True, f"{url}.git", url))

    def run(status: str, log: str) -> None:
        job = WorkflowJob(901, "deploy", status, "failure" if status == "completed" else None)
        github.add_run("bnb-lumen", 80, 1, [(job, log)])

    clock = [1000.0]
    logs = FakeTeamLogReader()
    logs.set(ns, [])
    store = MemorySnapshotStore()
    collector = Collector(
        sessions=database_of(auth).session,
        kubernetes=FakeKubernetesApi(),
        logs=logs,
        github=github,
        store=store,
        monotonic=lambda: clock[0],
    )
    target = TeamTarget(uuid.UUID(team), ns)

    run("in_progress", "")
    snap = await collector.collect(target)
    assert snap.build is None
    assert snap.build_error is None, "still running: pending, not an error"
    run("completed", "")
    snap = await collector.collect(target)
    assert snap.build is None, "an empty log is never kept"

    # GitHub is down: back off 30 s, then 60 s.
    github.refuse = GitHubUnavailableError("down")
    snap = await collector.collect(target)
    assert snap.build_error == BUILD_UNAVAILABLE
    assert github.lookups == 3
    clock[0] += 10
    snap = await collector.collect(target)
    assert github.lookups == 3, "not asked again within the back-off"
    assert snap.build_error == BUILD_UNAVAILABLE
    clock[0] += 25
    await collector.collect(target)
    assert github.lookups == 4
    clock[0] += 40
    await collector.collect(target)
    assert github.lookups == 4, "the second failure waits 60 s"

    # Back, finished, with a log: kept for good.
    github.refuse = None
    run("completed", "##[error]Process completed with exit code 1.\n")
    clock[0] += 30
    snap = await collector.collect(target)
    assert snap.build is not None
    assert snap.build.deployment_id == broken
    assert snap.build_error is None
    github.refuse = GitHubUnavailableError("down")
    assert (await collector.collect(target)).build == snap.build, "reused, GitHub not asked"

    # A missing App permission pauses every fetch for an hour and says so.
    newer = await deploy(
        auth, team, event_id, repo_id=7201, run_id=81, status="failed", sha="1" * 40, ago=0
    )
    github.refuse = PermissionMissingError("no actions:read")
    calls = github.lookups
    snap = await collector.collect(target)
    assert snap.build_error == BUILD_NO_PERMISSION
    clock[0] += 600
    snap = await collector.collect(target)
    assert github.lookups == calls + 1, "paused"
    assert snap.build_error == BUILD_NO_PERMISSION

    # After the pause, a run whose log never arrives stops being pending after 20 minutes.
    github.refuse = None
    clock[0] += 3600
    await collector.collect(target)
    clock[0] += 21 * 60
    snap = await collector.collect(target)
    assert snap.build_error == BUILD_NOT_AVAILABLE
    _ = newer


async def test_logs_are_not_shown_when_the_team_secret_cant_be_read(
    auth: AuthHarness, people: People
) -> None:
    event_id, team = await approved_team(auth, people)
    ns = await environment(auth, event_id, team, slug="lumen", repo_id=7301)
    k8s = FakeKubernetesApi()
    k8s.fail("get", kind="Secret", status=503)
    logs = FakeTeamLogReader()
    logs.set(ns, [ContainerLog("web-1", "web", "password could be here\n")])
    collector = Collector(
        sessions=database_of(auth).session,
        kubernetes=k8s,
        logs=logs,
        github=InMemoryGitHubClient(org=ORG),
        store=MemorySnapshotStore(),
    )
    snap = await collector.collect(TeamTarget(uuid.UUID(team), ns))
    assert snap.logs == []
    assert snap.logs_error == LOGS_UNCHECKED
    assert logs.calls == [], "not even read"
