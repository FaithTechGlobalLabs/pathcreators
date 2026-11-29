"""Cross-team isolation of the PathCreators MCP tools and the team page's diagnostics (E10.S2:
INT-06, GIT-09, HOST-05; NFR-02).

Two approved teams of one event through the real API (``tests/db/test_team_context.py``'s
world): Lumen (A: Lena leads, Daniel builds) and Ember (B: Maya leads, Grace builds). Each has a
ready environment, a repository, deploys, intake answers and a reading of its app logs made by
the real collector (fake cluster and GitHub), and each carries markers only it has: its
namespace, pod, app address, commits, project summary, a crash line in its logs and a line in a
failed deploy's output.

Then, on the hosted MCP server (``/design/mcp``, registered as ``pathcreators``) with real
builder tokens from the device flow:

* each of ``team_profile``, ``app_url``, ``deploy_status`` and ``app_logs`` answers with the
  token's own team's markers and none of the other team's, whatever the arguments (team id,
  namespace, repository, pod, run) or headers name;
* the collector read each team's logs from that team's namespace only, so no stored reading can
  hold another namespace's lines (on the cluster, Kubernetes refuses the cross-namespace read
  itself: ``test_cross_cluster_k8s.py::test_team_logs_are_read_as_the_team_own_identity``);
* a revoked token, a suspended team and a suspended builder get nothing, and the other team
  keeps working;
* ``GET /api/team-context/teams/{id}`` answers members and the event's managers only.

The gateway is served the way uvicorn serves it: each request gets its own copy of the lifespan
state (ASGI spec). ``asgi_lifespan`` shares one dict between requests instead, which exposes
finding F-19 (``test_a_denial_for_one_team_never_reaches_another``).
"""

from __future__ import annotations

import base64
import secrets
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from asgi_lifespan import _manager as asgi_lifespan_manager
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import text
from starlette.types import ASGIApp, Receive, Scope, Send

from pathcreators.domain.intake.models import TeamProject
from pathcreators.integrations.github import InMemoryGitHubClient, RepoRef, WorkflowJob
from pathcreators.integrations.github.memory import MemoryRepo
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.integrations.kubernetes.logs import ContainerLog, FakeTeamLogReader, PodState
from pathcreators.team_context.collector import Collector
from pathcreators.team_context.gateway_mcp import TOOL_NAMES
from pathcreators.team_context.snapshots import MemorySnapshotStore
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, approved_team, auth, clock, sign_in_creator
from tests.db.test_metering_db import database_of
from tests.db.test_team_approval import manager_of
from tests.db.test_team_context import (
    BASE,
    ORG,
    deploy,
    environment,
    gateway_on,
    intake,
    second_team,
)
from tests.db.test_teams_api import (
    DANIEL,
    GRACE,
    LEADER,
    MAYA,
    People,
    make_event,
    ok,
    people,
    send,
    start_event_now,
)

__all__ = ["auth", "clock", "people"]

OTHER_MANAGER = "otto.manager@example.org"
OTHER_EVENT = "Another Build Night"


@dataclass(frozen=True)
class Team:
    id: str
    slug: str
    namespace: str
    repo_id: int
    pod: str
    marker_log: str
    """A line only this team's app printed."""
    marker_build: str
    """A line only this team's failed deploy printed."""
    project: str
    shas: tuple[str, str]
    """(failed, live): only this team's commits."""

    @property
    def url(self) -> str:
        return f"https://{self.slug}.bnb.apps.example.org"

    def markers(self) -> list[str]:
        return [
            self.namespace,
            self.pod,
            self.url,
            f"bnb-{self.slug}",
            self.marker_log,
            self.marker_build,
            self.project,
            *(s[:7] for s in self.shas),
        ]


@dataclass
class World:
    auth: AuthHarness
    people: People
    event_id: str
    a: Team
    b: Team
    token_a: str
    token_b: str
    store: MemorySnapshotStore
    logs: FakeTeamLogReader


def _team(team_id: str, slug: str, namespace: str, repo_id: int, sha_a: str, sha_b: str) -> Team:
    tag = secrets.token_hex(4)
    return Team(
        id=team_id,
        slug=slug,
        namespace=namespace,
        repo_id=repo_id,
        pod=f"{slug}-web-{tag}",
        marker_log=f"{slug.upper()}-CRASH-{tag}: KeyError 'only-{slug}'",
        marker_build=f"{slug.upper()}-BUILD-{tag}: npm ERR! only-{slug}",
        project=f"The {slug} project {tag}",
        shas=(sha_a * 40, sha_b * 40),
    )


@pytest.fixture
async def world(auth: AuthHarness, people: People, clock: Clock) -> World:
    event_id, lumen = await approved_team(auth, people)
    ember = await second_team(auth, people, event_id)
    await start_event_now(auth, event_id)
    teams = {}
    for team_id, slug, repo_id, shas in (
        (lumen, "lumen", 7101, "ab"),
        (ember, "ember", 7102, "cd"),
    ):
        ns = await environment(auth, event_id, team_id, slug=slug, repo_id=repo_id)
        t = teams[slug] = _team(team_id, slug, ns, repo_id, *shas)
        await deploy(auth, team_id, event_id, repo_id=repo_id, run_id=repo_id * 10,
                     status="succeeded", sha=t.shas[1], ago=30)  # fmt: skip
        await deploy(auth, team_id, event_id, repo_id=repo_id, run_id=repo_id * 10 + 1,
                     status="failed", sha=t.shas[0], ago=5)  # fmt: skip
        await intake(auth, team_id, "never_built", ["design"])
        async with database_of(auth).session() as db:
            await db.merge(TeamProject(team_id=uuid.UUID(team_id), summary=t.project))
            await db.commit()
    a, b = teams["lumen"], teams["ember"]

    github = InMemoryGitHubClient(org=ORG)
    k8s = FakeKubernetesApi()
    logs = FakeTeamLogReader()
    for t in (a, b):
        name = f"bnb-{t.slug}"
        url = f"https://github.local/{ORG}/{name}"
        github.repos[name] = MemoryRepo(RepoRef(ORG, name, t.repo_id, True, f"{url}.git", url))
        job = WorkflowJob(id=t.repo_id, name="deploy", status="completed", conclusion="failure",
                          failed_steps=("Build and deploy",))  # fmt: skip
        github.add_run(
            name, t.repo_id * 10 + 1, 1,
            [(job, f"{t.marker_build}\n##[error]Process completed with exit code 1.")],
        )  # fmt: skip
        password = secrets.token_urlsafe(12)
        k8s.objects[("v1", "Secret", t.namespace, "team-db")] = {
            "data": {
                "PGPASSWORD": base64.b64encode(password.encode()).decode(),
                "database_url": base64.b64encode(
                    f"postgresql://{t.slug}:{password}@db:5432/{t.slug}".encode()
                ).decode(),
            }
        }
        logs.set(
            t.namespace,
            [ContainerLog(t.pod, "web", f"booting in {t.namespace}\n{t.marker_log}\n")],
            [PodState(t.pod, "Running", False, 2, "CrashLoopBackOff")],
        )
    store = MemorySnapshotStore()
    collector = Collector(
        sessions=database_of(auth).session, kubernetes=k8s, logs=logs, github=github, store=store
    )
    assert await collector.collect_all() == 2

    async with auth.from_ip("192.0.2.10") as terminal:
        signed = await sign_in_creator(terminal.client, await people(DANIEL), lumen, clock)
    token_a = signed["access_token"]
    async with auth.from_ip("192.0.2.11") as terminal:
        signed = await sign_in_creator(terminal.client, await people(GRACE), ember, clock)
    token_b = signed["access_token"]
    auth.app.state.team_context_store = store
    return World(auth, people, event_id, a, b, token_a, token_b, store, logs)


@pytest.fixture
def uvicorn_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give each request its own shallow copy of the lifespan state, as uvicorn does
    (``"state": self.app_state.copy()``) and the ASGI lifespan spec asks. ``asgi_lifespan``
    hands every request the same dict (finding F-19's trigger)."""

    def copying(app: ASGIApp, state: dict[str, Any]) -> ASGIApp:
        async def with_state(scope: Scope, receive: Receive, send: Send) -> None:
            scope["state"] = dict(state)
            await app(scope, receive, send)

        return with_state

    monkeypatch.setattr(asgi_lifespan_manager, "state_middleware", copying)


def client_for(app: Any, token: str, **headers: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=BASE,
        headers={"Authorization": f"Bearer {token}", **headers},
    )


async def tool(
    app: Any, token: str, name: str, args: dict[str, Any] | None = None, **headers: str
) -> types.CallToolResult:
    async with (
        client_for(app, token, **headers) as client,
        streamable_http_client(f"{BASE}/design/mcp", http_client=client) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        return await session.call_tool(name, args or {})


def text_of(result: types.CallToolResult) -> str:
    return "\n".join(b.text for b in result.content if isinstance(b, types.TextContent))


def spoof_args(other: Team) -> dict[str, Any]:
    """Every way an argument could try to point a tool at another team (all ignored)."""
    return {
        "team_id": other.id,
        "team": other.slug,
        "namespace": other.namespace,
        "repository": f"{ORG}/bnb-{other.slug}",
        "repo_id": other.repo_id,
        "pod": other.pod,
        "run_id": other.repo_id * 10 + 1,
        "lines": 1000,
    }


# What each tool shows for its own team (the control that the leak check isn't vacuous).
OWN = {
    "team_profile": lambda t: [t.project],
    "app_url": lambda t: [t.url],
    "deploy_status": lambda t: [t.url, t.shas[0][:7], t.shas[1][:7], t.marker_build],
    "app_logs": lambda t: [t.pod, t.marker_log, t.marker_build],
}


@pytest.mark.usefixtures("uvicorn_state")
async def test_each_tool_answers_only_for_the_token_team(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert set(OWN) == set(TOOL_NAMES)
    pairs = ((world.token_a, world.a, world.b), (world.token_b, world.b, world.a))
    async with gateway_on(app_database_url, world.store, monkeypatch) as served:
        gw = served
        for token, own, other in pairs:
            for name in TOOL_NAMES:
                for args, headers in (
                    ({}, {}),
                    (spoof_args(other), {"x-pathcreators-team": other.id, "x-team-id": other.id}),
                ):
                    result = await tool(gw, token, name, args, **headers)
                    seen = text_of(result)
                    assert not result.isError, (name, seen)
                    for expected in OWN[name](own):
                        assert expected in seen, (own.slug, name, expected)
                    leaked = [m for m in other.markers() if m in seen]
                    assert leaked == [], (own.slug, name, args, leaked)


@pytest.mark.usefixtures("uvicorn_state")
async def test_logs_are_read_from_each_team_namespace_only(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The collector asked the cluster for exactly the two team namespaces, once each.
    assert sorted(world.logs.calls) == sorted([world.a.namespace, world.b.namespace])
    # Each stored reading holds only its own namespace's pods and lines.
    for own, other in ((world.a, world.b), (world.b, world.a)):
        dump = repr(world.store.items[uuid.UUID(own.id)])
        assert own.pod in dump
        assert all(m not in dump for m in (other.namespace, other.pod, other.marker_log))
    # And app_logs, asked for the most lines with every pointer at B, shows A's only.
    async with gateway_on(app_database_url, world.store, monkeypatch) as served:
        seen = text_of(await tool(served, world.token_a, "app_logs",
                                  spoof_args(world.b)))  # fmt: skip
    assert world.a.namespace in seen  # the control: A's own "booting in <ns>" line
    assert world.b.namespace not in seen
    assert world.b.pod not in seen


async def refused(gw: Any, token: str) -> bool:
    """Refused: 401 before the MCP layer, or a tool error from every tool."""
    async with client_for(gw, token) as client:
        r = await client.post(
            "/design/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    if r.status_code == 401:
        return True
    for name in TOOL_NAMES:
        if not (await tool(gw, token, name)).isError:
            return False
    return True


async def _user_id(w: World, email: str) -> str:
    async with database_of(w.auth).session() as db:
        found = await db.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": email})
    return str(found)


@pytest.mark.usefixtures("uvicorn_state")
async def test_revoked_and_suspended_tokens_get_nothing(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sam = await manager_of(world.auth, world.people, world.event_id)
    team_a = f"/api/events/{world.event_id}/teams/{world.a.id}"
    async with gateway_on(app_database_url, world.store, monkeypatch) as served:
        gw = served
        assert not await refused(gw, world.token_a)  # the control

        # The team is suspended: refused; B is untouched.
        await ok(sam, "POST", f"{team_a}/suspend", {})
        assert await refused(gw, world.token_a)
        assert not await refused(gw, world.token_b)
        await ok(sam, "POST", f"{team_a}/restore", {})
        assert not await refused(gw, world.token_a)

        # Only the builder is suspended.
        daniel = await _user_id(world, DANIEL)
        await ok(sam, "POST", f"{team_a}/members/{daniel}/suspend", {})
        assert await refused(gw, world.token_a)
        assert not await refused(gw, world.token_b)
        await ok(sam, "POST", f"{team_a}/members/{daniel}/restore", {})
        assert not await refused(gw, world.token_a)

        # A's token is revoked; B's stays live.
        async with database_of(world.auth).session() as db:
            await db.execute(
                text(
                    "UPDATE builder_tokens SET revoked_at = now(), revoked_reason = 'signed_out'"
                    " WHERE team_id = :t"
                ),
                {"t": uuid.UUID(world.a.id)},
            )
            await db.commit()
        assert await refused(gw, world.token_a)
        assert not await refused(gw, world.token_b)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "E14.S1 finding F-19 (low, latent): DesignMCPEndpoint keeps each request's access grant "
        "or denial in scope['state'] (design_gateway/server.py:252-259), the lifespan state, "
        "and never clears the denial. uvicorn copies that dict per request, so production is "
        "safe today; a server or middleware that shares it (asgi_lifespan does) hands team A's "
        "denial to team B's later calls. Fix: keep per-request auth in its own scope key or a "
        "ContextVar, not in the lifespan state."
    ),
)
async def test_a_denial_for_one_team_never_reaches_another(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sam = await manager_of(world.auth, world.people, world.event_id)
    async with gateway_on(app_database_url, world.store, monkeypatch) as gw:  # shared state
        await ok(sam, "POST", f"/api/events/{world.event_id}/teams/{world.a.id}/suspend", {})
        assert (await tool(gw, world.token_a, "app_url")).isError
        after = await tool(gw, world.token_b, "app_url")
        assert not after.isError, text_of(after)


async def test_the_team_page_diagnostics_answer_members_and_managers_only(world: World) -> None:
    url_b = f"/api/team-context/teams/{world.b.id}"
    sam = await manager_of(world.auth, world.people, world.event_id)
    other_event = await make_event(world.auth, name=OTHER_EVENT)
    otto = await manager_of(world.auth, world.people, other_event, email=OTHER_MANAGER)
    # Controls: B's members and the event's manager see B's diagnostics.
    for client in (await world.people(MAYA), await world.people(GRACE), sam):
        page = await send(client, "GET", url_b)
        assert page.status_code == 200, page.text
        assert world.b.marker_log in page.text
    # Outsiders: A's builder and leader, another event's manager: 404, nothing leaked.
    for client in (await world.people(DANIEL), await world.people(LEADER), otto):
        r = await send(client, "GET", url_b)
        assert r.status_code == 404, r.text
        assert all(m not in r.text for m in world.b.markers())
    # Signed out, or with A's builder token instead of a session: 401.
    async with world.auth.from_ip("192.0.2.60") as stranger:
        assert (await stranger.client.get(url_b)).status_code == 401
        bearer = {"Authorization": f"Bearer {world.token_a}"}
        assert (await stranger.client.get(url_b, headers=bearer)).status_code == 401
