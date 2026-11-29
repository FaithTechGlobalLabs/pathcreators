"""Cross-team tokens and sessions (NFR-02, NFR-04): what team A's builder token and team A's
signed-in members can do to team B.

Two approved teams of one event, through the real API: Lumen (A: Lena leads, Daniel builds)
and Orbit (B: Grace leads and builds). Each builder signs Creator in with the device flow, so
the tokens are real. Then:

* the AI gateway (real app, database-backed access pipeline, fake Anthropic upstream): usage
  is charged to the token's team whatever the request claims, and A exhausting its quota
  leaves B's untouched;
* the design MCP gateway (real app, fake Mobbin): the same for design searches;
* the web API: every team-scoped endpoint, as A's member session, as A's builder token, and
  as an event manager of another event, against B; each refusal has a control on A's own
  team so a broken route can't pass for isolation;
* the builder-token endpoints take the team from the token, never from the request.

The PathCreators MCP tools (E10.S2) get the same treatment in ``test_cross_team_context.py``.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx as httpx1
import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators.db.settings import DatabaseSettings
from pathcreators.design_gateway.limits import MemoryDesignLimiter
from pathcreators.design_gateway.wiring import DesignOverrides
from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.metering.design import team_requests_used
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.gateway.quota.service import StaticQuotaSource
from pathcreators.gateway.quota.store import MemoryQuotaStore
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, auth, clock, sign_in_creator
from tests.db.test_team_approval import manager_of, team_with_builder
from tests.db.test_teams_api import (
    People,
    _db,
    make_event,
    ok,
    people,
    register,
    send,
    start_event_now,
)
from tests.fakes.mobbin.testing import FakeMobbin
from tests.gateway.conftest import MemoryUsageSink, events, msg_body
from tests.gateway.fakes import anthropic_upstream
from tests.gateway.quota_support import quota_state

__all__ = ["auth", "clock", "people"]

GRACE = "grace@example.org"
"""Team B's leader, who also builds."""
DANIEL = "daniel@example.org"
LEADER = "lena.leader@example.org"
OTHER_MANAGER = "otto.manager@example.org"
"""Manages a different event: no rights on either team."""
SPOOF_HEADERS = (
    "x-pathcreators-team",
    "x-pathcreators-team-id",
    "x-team-id",
    "x-pathcreators-event",
    "x-builder-id",
    "anthropic-team-id",
)


@dataclass
class World:
    auth: AuthHarness
    people: People
    event_id: str
    other_event_id: str
    a: str
    b: str
    token_a: str
    token_b: str

    async def as_(self, email: str) -> AuthHarness:
        return await self.people(email)


@pytest.fixture
async def world(auth: AuthHarness, people: People, clock: Clock) -> World:
    event_id, a = await team_with_builder(auth, people)
    grace = await people(GRACE)
    b = (await register(grace, event_id, name="Orbit"))["id"]
    me = (await ok(grace, "GET", f"/api/teams/{b}"))["my_user_id"]
    await ok(grace, "PATCH", f"/api/teams/{b}/members/{me}", {"is_builder": True})
    sam = await manager_of(auth, people, event_id)
    for team in (a, b):
        await ok(sam, "POST", f"/api/teams/{team}/approve", {})
    await start_event_now(auth, event_id)
    other_event_id = await make_event(auth, name="Another Build Night")
    await manager_of(auth, people, other_event_id, email=OTHER_MANAGER)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        token_a = (await sign_in_creator(terminal.client, daniel, a, clock))["access_token"]
    async with auth.from_ip("192.0.2.20") as terminal:
        token_b = (await sign_in_creator(terminal.client, grace, b, clock))["access_token"]
    return World(auth, people, event_id, other_event_id, a, b, token_a, token_b)


def bearer(token: str) -> dict[str, str]:
    """Claude Code sends the apiKeyHelper output as both headers."""
    return {"authorization": f"Bearer {token}", "x-api-key": token}


# --- the AI gateway -------------------------------------------------------------------------


@dataclass
class AiGateway:
    client: httpx.AsyncClient
    usage: MemoryUsageSink
    quotas: StaticQuotaSource
    store: MemoryQuotaStore
    upstream: Any


@asynccontextmanager
async def ai_gateway(
    w: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AiGateway]:
    """The real gateway with its database-backed access pipeline. Quotas are held in memory
    so the test can make A's tiny and B's generous."""
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    get_settings.cache_clear()
    pool_key = "sk-fake-" + secrets.token_hex(12)
    fake = anthropic_upstream.create_app("anthropic-1", pool_key)
    credential_id = uuid.uuid4()
    usage = MemoryUsageSink()
    event = uuid.UUID(w.event_id)
    quotas = StaticQuotaSource(
        {
            uuid.UUID(w.a): quota_state(uuid.UUID(w.a), event, request_limit=2),
            uuid.UUID(w.b): quota_state(uuid.UUID(w.b), event),
        }
    )
    store = MemoryQuotaStore()
    app = create_gateway(
        upstreams=StaticUpstreamSource(
            [
                UpstreamSpec(
                    name="anthropic-1",
                    type=UpstreamType.ANTHROPIC_API,
                    base_url="http://anthropic.test",
                    credential_id=credential_id,
                )
            ]
        ),
        credentials=StaticCredentialResolver({credential_id: pool_key}),
        policies=StaticPolicySource(RoutingPolicy()),
        usage=usage,
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        quotas=quotas,
        quota_store=store,
        http_client=lambda: httpx.AsyncClient(
            mounts={"http://anthropic.test": httpx.ASGITransport(app=fake)}
        ),
    )
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            yield AiGateway(client, usage, quotas, store, fake.state.fake)


async def test_ai_usage_is_charged_to_the_token_team_whatever_the_request_claims(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ai_gateway(world, app_database_url, monkeypatch) as gw:
        body = msg_body("MOCK:WRITE path=/work/a.txt content=hi")
        body["metadata"] = {"user_id": world.b}
        spoofed = {**bearer(world.token_a), **dict.fromkeys(SPOOF_HEADERS, world.b)}
        r = await gw.client.post(f"/v1/messages?team_id={world.b}", json=body, headers=spoofed)
        assert r.status_code == 200, r.text
        assert events(r.content)[-1][0] == "message_stop"
        record = gw.usage.records[-1]
        assert (str(record.team_id), str(record.event_id)) == (world.a, world.event_id)
        # The PathCreators-style claims didn't reach the upstream either (``anthropic-*``
        # headers are forwarded by design, gateway/providers/headers.py, and mean nothing to
        # PathCreators).
        sent = gw.upstream.requests[-1]
        sent_headers = {k.lower() for k in dict(sent.get("headers", {}))}
        assert not sent_headers & {h for h in SPOOF_HEADERS if h.startswith("x-")}, sent_headers
        b_usage = await gw.store.usage(uuid.UUID(world.b))
        assert b_usage is None or b_usage.used_requests == 0


async def test_team_a_exhausting_its_quota_leaves_team_b_untouched(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ai_gateway(world, app_database_url, monkeypatch) as gw:
        body = msg_body("hello", tools=False)
        for _ in range(2):
            r = await gw.client.post("/v1/messages", json=body, headers=bearer(world.token_a))
            assert r.status_code == 200, r.text
        refused = await gw.client.post("/v1/messages", json=body, headers=bearer(world.token_a))
        assert refused.status_code == 429, refused.text
        assert refused.json()["error"]["pathcreators_code"].startswith("quota")
        # A can't borrow B's quota by naming B anywhere in the request.
        sneaky = {**bearer(world.token_a), **dict.fromkeys(SPOOF_HEADERS, world.b)}
        refused = await gw.client.post(f"/v1/messages?team_id={world.b}", json=body, headers=sneaky)
        assert refused.status_code == 429, refused.text
        # B is unaffected, and its counters hold only its own request.
        r = await gw.client.post("/v1/messages", json=body, headers=bearer(world.token_b))
        assert r.status_code == 200, r.text
        a_usage = await gw.store.usage(uuid.UUID(world.a))
        b_usage = await gw.store.usage(uuid.UUID(world.b))
        assert a_usage is not None
        assert b_usage is not None
        assert (a_usage.used_requests, b_usage.used_requests) == (2, 1)
        # Refusals are recorded without a team; every charged record names the token's team.
        charged = [r for r in gw.usage.records if r.team_id is not None]
        assert sorted(str(r.team_id) for r in charged) == sorted([world.a, world.a, world.b])


async def test_a_token_from_another_team_or_no_team_is_refused(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ai_gateway(world, app_database_url, monkeypatch) as gw:
        body = msg_body("hello", tools=False)
        for headers in (
            {},
            bearer("pcb_" + secrets.token_urlsafe(32)),  # well-formed, never issued
            bearer(world.token_a[:-2] + ("AA" if not world.token_a.endswith("AA") else "BB")),
            {"authorization": f"Basic {world.token_a}"},
        ):
            r = await gw.client.post("/v1/messages", json=body, headers=headers)
            assert r.status_code == 401, (headers.keys(), r.text)
        assert gw.upstream.requests == []


@pytest.mark.xfail(
    strict=True,
    reason=(
        "E14.S1 finding F-02 (medium; fix on chore/security-batch-1): count_tokens is "
        "admitted with consume=False, which "
        "returns before the team's rate and concurrency checks (gateway/quota/service.py:245, "
        "gateway/quota/store.py:357), yet it is sent to the shared upstream pool, whose 429s "
        "trip a key for every team (gateway/providers/pool.py:367). One builder can drain the "
        "org's rate limit. Fix: give count_tokens its own team bucket."
    ),
)
async def test_count_tokens_is_rate_limited_per_team(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with ai_gateway(world, app_database_url, monkeypatch) as gw:
        gw.quotas.set(uuid.UUID(world.a), rate_per_minute=1, burst=1, request_limit=1000)
        body = {"model": "claude-sonnet-4-5", "messages": [{"role": "user", "content": "x"}]}
        statuses = [
            (
                await gw.client.post(
                    "/v1/messages/count_tokens", json=body, headers=bearer(world.token_a)
                )
            ).status_code
            for _ in range(10)
        ]
        assert 429 in statuses, f"10 count_tokens calls in a burst of 1: {statuses}"


# --- the design MCP gateway -----------------------------------------------------------------


@asynccontextmanager
async def design_gateway(
    app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Any, FakeMobbin]]:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    monkeypatch.setenv("PATHCREATORS_DESIGN_METERING_FLUSH_SECONDS", "60")  # flushed by hand
    get_settings.cache_clear()
    fake = FakeMobbin.create()
    http = fake.http()
    app = create_gateway(
        upstreams=StaticUpstreamSource([]),
        credentials=StaticCredentialResolver({}),
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        design=DesignOverrides(mobbin=fake.client(http=http), limiter=MemoryDesignLimiter()),
    )
    try:
        async with LifespanManager(app) as manager:
            app.state.asgi = manager.app
            yield app, fake
    finally:
        await http.aclose()
        get_settings.cache_clear()


async def design_call(
    app: Any, token: str, tool: str, args: dict[str, Any], extra: dict[str, str] | None = None
) -> types.CallToolResult:
    base = "http://gw.test"
    async with (
        httpx1.AsyncClient(
            transport=httpx1.ASGITransport(app=app.state.asgi),
            base_url=base,
            headers={"Authorization": f"Bearer {token}", **(extra or {})},
        ) as client,
        streamable_http_client(f"{base}/design/mcp", http_client=client) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        return await session.call_tool(tool, args)


async def test_design_searches_are_charged_to_the_token_team_and_quotas_are_separate(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (await _db(world.auth)).session() as db:
        await db.execute(
            text("UPDATE events SET quota_design_requests = 1 WHERE id = :id"),
            {"id": uuid.UUID(world.event_id)},
        )
        await db.commit()
    async with design_gateway(app_database_url, monkeypatch) as (app, fake):
        spoof = dict.fromkeys(SPOOF_HEADERS, world.b)
        found = await design_call(
            app, world.token_a, "search_screens", {"query": "checkout"}, spoof
        )
        assert not found.isError
        refused = await design_call(
            app, world.token_a, "search_screens", {"query": "checkout"}, spoof
        )
        assert refused.isError  # A's quota of 1 is used up...
        found = await design_call(app, world.token_b, "search_screens", {"query": "checkout"})
        assert not found.isError  # ...and B's is still whole.
        assert len(fake.state.searches()) == 2
        await app.state.design_gateway.usage.flush()
        async with (await _db(world.auth)).session() as db:
            assert await team_requests_used(db, uuid.UUID(world.a)) == 1
            assert await team_requests_used(db, uuid.UUID(world.b)) == 1


async def test_the_design_gateway_refuses_requests_without_a_live_token(
    world: World, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        design_gateway(app_database_url, monkeypatch) as (app, _),
        httpx1.AsyncClient(
            transport=httpx1.ASGITransport(app=app.state.asgi), base_url="http://gw.test"
        ) as client,
    ):
        init = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "probe", "version": "0"},
            },
        }
        accept = {"accept": "application/json, text/event-stream"}
        for headers in (
            accept,
            {**accept, "authorization": "Bearer pcb_" + secrets.token_urlsafe(32)},
            {**accept, "mcp-session-id": world.b, "x-team-id": world.b},
        ):
            r = await client.post("/design/mcp", json=init, headers=headers)
            assert r.status_code == 401, (headers, r.status_code, r.text[:200])


# --- the web API ------------------------------------------------------------------------------

# Team-scoped reads of the team page (``{team}`` is replaced by A or B).
TEAM_READS = (
    "/api/teams/{team}",
    "/api/teams/{team}/invites",
    "/api/ai-usage/teams/{team}",
    "/api/design-usage/teams/{team}",
    "/api/team-readiness/teams/{team}",
    "/api/team-boards/{team}",
    "/api/team-repository/teams/{team}",
    "/api/deployments/teams/{team}",
    "/api/team-close/teams/{team}",
    "/api/event-close/teams/{team}/window",
    "/api/intake/teams/{team}/me",
    "/api/intake/teams/{team}/members",
    "/api/intake/teams/{team}/project",
    "/api/help/teams/{team}/mine",
    "/api/inspiration/teams/{team}",
    "/api/team-context/teams/{team}",  # E10.S2: app logs and failed-deploy output
)
# Team-scoped writes A's leader might try on B (method, path, body).
TEAM_WRITES: tuple[tuple[str, str, Any], ...] = (
    ("POST", "/api/teams/{team}/invites", {"email": "mallory@example.org"}),
    ("POST", "/api/teams/{team}/join-link", None),
    ("POST", "/api/teams/{team}/withdraw", {}),
    ("PATCH", "/api/teams/{team}/members/{member}", {"is_builder": False}),
    ("DELETE", "/api/teams/{team}/members/{member}", None),
    ("POST", "/api/teams/{team}/leader", {"user_id": "{member}"}),
    ("POST", "/api/help/teams/{team}", {"message": "help"}),
    ("POST", "/api/team-repository/teams/{team}", {"name": "stolen-repo"}),
    ("POST", "/api/team-repository/teams/{team}/members/{member}/resend", None),
    ("POST", "/api/team-boards/{team}/replace", {}),
    ("POST", "/api/team-close/teams/{team}/transfer", {}),
    ("POST", "/api/team-close/teams/{team}/database-download", {}),
    ("PUT", "/api/intake/teams/{team}/project", {"summary": "pwned"}),
    # Would spend B's design searches (E10.S3).
    ("POST", "/api/inspiration/teams/{team}/search", {"query": "checkout"}),
)
# Event-scoped manager views of the event both teams are in.
MANAGER_READS = (
    "/api/teams/events/{event}",
    "/api/ai-usage/events/{event}/teams",
    "/api/design-usage/events/{event}/teams",
    "/api/console-overview/events/{event}",
    "/api/help/events/{event}",
    "/api/team-environments/events/{event}",
    "/api/intake-summary/teams/{team}",
    "/api/team-close/events/{event}/report",
    "/api/events/{event}/audit",
)
REFUSED = {401, 403, 404}


async def _user_id(w: World, email: str) -> str:
    async with (await _db(w.auth)).session() as db:
        found = await db.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": email})
    return str(found)


def _fill(value: Any, **names: str) -> Any:
    if isinstance(value, str):
        return value.format(**names)
    if isinstance(value, dict):
        return {k: _fill(v, **names) for k, v in value.items()}
    return value


LEADER_ONLY_READS = {"/api/teams/{team}/invites", "/api/intake/teams/{team}/members"}
"""Daniel isn't his team's leader: these answer 403 on his own team, 404 on another."""


async def test_a_member_session_reads_nothing_of_another_team(world: World) -> None:
    daniel = await world.as_(DANIEL)
    seen = {}
    for path in TEAM_READS:
        own = await send(daniel, "GET", path.format(team=world.a))
        other = await send(daniel, "GET", path.format(team=world.b))
        seen[path] = (own.status_code, other.status_code)
    # Another team's resources don't exist for a stranger (404, not 403: no oracle), and the
    # control on Daniel's own team shows each route answers him.
    expected = {p: (403 if p in LEADER_ONLY_READS else 200, 404) for p in TEAM_READS}
    assert seen == expected


async def test_a_leader_changes_nothing_of_another_team(world: World) -> None:
    lena = await world.as_(LEADER)
    member_b = await _user_id(world, GRACE)
    before = (await ok(await world.as_(GRACE), "GET", f"/api/teams/{world.b}"))["members"]
    answers = {}
    for method, path, body in TEAM_WRITES:
        url = path.format(team=world.b, member=member_b)
        r = await send(lena, method, url, _fill(body, member=member_b))
        answers[(method, path)] = r.status_code
    assert answers == dict.fromkeys(answers, 404), answers
    # The control: the same session, CSRF token and route work on Lena's own team.
    control = await send(lena, "POST", f"/api/help/teams/{world.a}", {"message": "control"})
    assert control.status_code in (200, 201), control.text
    after = (await ok(await world.as_(GRACE), "GET", f"/api/teams/{world.b}"))["members"]
    assert after == before


async def test_members_and_other_events_managers_get_no_manager_views(world: World) -> None:
    daniel = await world.as_(DANIEL)
    otto = await world.as_(OTHER_MANAGER)
    sam = await manager_of(world.auth, world.people, world.event_id)
    for path in MANAGER_READS:
        url = path.format(event=world.event_id, team=world.b)
        assert (await send(sam, "GET", url)).status_code == 200, url  # the control
        for who, client in (("member", daniel), ("other manager", otto)):
            r = await send(client, "GET", url)
            assert r.status_code in REFUSED, (who, url, r.status_code)
    # Another event's manager can't act on this event's teams either.
    for method, url in (
        ("POST", f"/api/teams/{world.b}/approve"),
        ("POST", f"/api/team-environments/teams/{world.b}/provision"),
        ("POST", f"/api/events/{world.other_event_id}/teams/{world.b}/suspend"),
    ):
        r = await send(otto, method, url, {})
        assert r.status_code in REFUSED, (url, r.status_code, r.text)


async def test_a_builder_token_opens_no_browser_endpoint(world: World) -> None:
    """The builder token is for the gateways and Creator only: it isn't a session."""
    async with world.auth.from_ip("192.0.2.30") as terminal:
        for path in TEAM_READS:
            for team in (world.a, world.b):
                r = await terminal.client.get(path.format(team=team), headers=bearer(world.token_a))
                assert r.status_code == 401, (path, team, r.status_code)


async def test_builder_token_endpoints_take_the_team_from_the_token(world: World) -> None:
    async with world.auth.from_ip("192.0.2.40") as terminal:
        for token, team in ((world.token_a, world.a), (world.token_b, world.b)):
            other = world.b if team == world.a else world.a
            spoof = {**bearer(token), **dict.fromkeys(SPOOF_HEADERS, other)}
            session = await terminal.client.get(
                f"/api/creator/session?team_id={other}", headers=spoof
            )
            assert session.status_code == 200, session.text
            assert session.json()["team"]["id"] == team
            usage = await terminal.client.get(f"/api/ai-usage/me?team_id={other}", headers=spoof)
            assert usage.status_code == 200, usage.text
            assert usage.json()["team_id"] == team
            deploys = await terminal.client.get(
                f"/api/creator/deploys?team_id={other}", headers=spoof
            )
            assert deploys.status_code == 200, deploys.text
            assert deploys.json()["team_id"] == team
            whoami = await terminal.client.get(f"/api/creator/me?team_id={other}", headers=spoof)
            assert whoami.status_code == 200, whoami.text
            assert other not in whoami.text
