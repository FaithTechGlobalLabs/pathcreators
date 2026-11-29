"""E10.S3 end to end on Postgres: design inspiration on the team page (DES-06, D-02), through the
API, the design gateway's service layer and the fake Mobbin REST API (the real client).

The story demo is ``test_demo_participant_searches_donation_flow_then_reaches_the_quota``:
Maya, a participant (not a builder), searches "donation flow" on her team page; Daniel, a
builder, searches from Claude Code (the MCP endpoint); both draw on the one design quota until
Maya sees "Design quota reached". Every search is metered into ``design_usage``, per person.
The browser half of the demo is ``frontend/e2e/inspiration-demo.spec.ts``.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager
from httpx2 import ASGITransport, AsyncClient
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.design_gateway.limits import MemoryDesignLimiter
from pathcreators.design_gateway.wiring import DesignOverrides
from pathcreators.domain.upstreams import StaticUpstreamSource
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.metering.design import DesignUsageWriter
from pathcreators.gateway.metering.models import DesignUsage
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.inspiration.service import use_design_overrides
from pathcreators.integrations.mobbin import UnconfiguredMobbinClient
from pathcreators.settings import get_settings
from tests.db._auth_support import BASE_URL, AuthHarness
from tests.db.test_access_invalidation import redis_url
from tests.db.test_design_gateway_db import user_id_of
from tests.db.test_device_flow import Clock, approved_team, auth, clock, sign_in_creator
from tests.db.test_metering_db import database_of
from tests.db.test_team_approval import manager_of
from tests.db.test_teams_api import (
    DANIEL,
    LEADER,
    MAYA,
    People,
    accept,
    join_link,
    ok,
    people,
    problem,
    send,
    start_event_now,
)
from tests.design_gateway.support import text_of
from tests.fakes.mobbin.testing import FakeMobbin

__all__ = ["auth", "clock", "people", "redis_url"]

GW = "http://gw.test"


@dataclass
class Shared:
    """What the API and the gateway share in these tests: the fake Mobbin and one limiter
    (in production, one Redis)."""

    fake: FakeMobbin
    limiter: MemoryDesignLimiter
    http: Any

    def overrides(self) -> DesignOverrides:
        return DesignOverrides(mobbin=self.fake.client(http=self.http), limiter=self.limiter)


@pytest.fixture(autouse=True)
async def shared(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Shared]:
    """Set before the ``auth`` fixture starts the API, whose lifespan builds the search."""
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    monkeypatch.setenv("PATHCREATORS_DESIGN_METERING_FLUSH_SECONDS", "60")  # flushed by hand
    fake = FakeMobbin.create()
    # The API's own settings name the (fake) Mobbin, as in production: its images' host.
    monkeypatch.setenv("PATHCREATORS_MOBBIN_API_URL", fake.api_url)
    get_settings.cache_clear()
    http = fake.http()
    s = Shared(fake=fake, limiter=MemoryDesignLimiter(), http=http)
    use_design_overrides(s.overrides())
    yield s
    use_design_overrides(None)
    await http.aclose()
    get_settings.cache_clear()


async def participant_team(auth: AuthHarness, people: People) -> tuple[str, str, AuthHarness]:
    """Lena leads, Daniel builds, Maya (a participant) joined; approved, window open."""
    event_id, team_id = await approved_team(auth, people)
    maya = await people(MAYA)
    leader = await people(LEADER)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200
    return event_id, team_id, maya


async def _set(auth: AuthHarness, sql: str, **params: Any) -> None:
    async with database_of(auth).session() as db:
        await db.execute(text(sql), params)
        await db.commit()


async def set_quota(auth: AuthHarness, event_id: str, quota: int) -> None:
    await _set(
        auth,
        "UPDATE events SET quota_design_requests = :q WHERE id = :id",
        q=quota,
        id=uuid.UUID(event_id),
    )


def search_url(team_id: str) -> str:
    return f"/api/inspiration/teams/{team_id}/search"


def status_url(team_id: str) -> str:
    return f"/api/inspiration/teams/{team_id}"


def api_writer(auth: AuthHarness) -> DesignUsageWriter:
    usage = auth.app.state.design_gateway.usage
    assert isinstance(usage, DesignUsageWriter)
    return usage


@asynccontextmanager
async def gateway_with(shared: Shared, app_database_url: str) -> AsyncIterator[Any]:
    """The design gateway process (MCP), on the same database and the shared limiter."""
    app = create_gateway(
        upstreams=StaticUpstreamSource([]),
        credentials=StaticCredentialResolver({}),
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        design=shared.overrides(),
    )
    async with LifespanManager(app) as manager:
        yield app, manager.app


async def mcp_call(asgi: Any, token: str, query: str) -> types.CallToolResult:
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=asgi),
            base_url=GW,
            headers={"Authorization": f"Bearer {token}"},
        ) as client,
        streamable_http_client(f"{GW}/design/mcp", http_client=client) as (r, w, _),
        ClientSession(r, w) as session,
    ):
        await session.initialize()
        return await session.call_tool("search_flows", {"query": query})


@asynccontextmanager
async def fresh_api(
    app_database_url: str, browser: AuthHarness
) -> AsyncIterator[tuple[AsyncClient, str]]:
    """Another API process on the same database (started with the current settings and
    overrides), with ``browser``'s sign-in."""
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with (
        LifespanManager(app) as manager,
        AsyncClient(transport=ASGITransport(app=manager.app), base_url=BASE_URL) as client,
    ):
        for cookie in browser.client.cookies.jar:
            client.cookies.set(cookie.name, cookie.value or "", domain=cookie.domain)
        session = await client.get("/api/auth/session")  # this process's CSRF token
        assert session.json()["authenticated"] is True
        yield client, str(session.json()["csrf_token"])


# --- the demo ----------------------------------------------------------------------------------


async def test_demo_participant_searches_donation_flow_then_reaches_the_quota(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    shared: Shared,
    app_database_url: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 3)
    maya_id = await user_id_of(auth, MAYA)
    daniel_id = await user_id_of(auth, DANIEL)

    ready = await send(maya, "GET", status_url(team_id))
    assert ready.status_code == 200, ready.text
    assert ready.headers["cache-control"] == "no-store"
    assert ready.json() == {
        "team_id": team_id,
        "state": "ready",
        "message": None,
        "searches_used": 0,
        "searches_limit": 3,
        "searches_left": 3,
    }

    # Maya searches "donation flow" on the team page.
    found = await send(
        maya, "POST", search_url(team_id), {"query": "donation flow", "kind": "flow"}
    )
    assert found.status_code == 200, found.text
    assert found.headers["cache-control"] == "no-store", "never cached (DES-07)"
    body = found.json()
    assert (body["query"], body["kind"], body["platform"]) == ("donation flow", "flow", "web")
    assert (body["searches_used"], body["searches_limit"], body["searches_left"]) == (1, 3, 2)
    assert len(body["results"]) == 8, "design_max_results"
    first = body["results"][0]
    assert first["title"] == "Donation Flow flow 1"
    assert first["app"]
    assert first["screens"] >= 3
    assert first["image_url"].startswith(f"{shared.fake.api_url}/images/"), "Mobbin's host"
    assert first["link"].startswith("https://mobbin.com/flows/"), "credit: its page on Mobbin"
    (sent,) = shared.fake.state.searches()
    assert sent["body"] == {"query": "donation flow", "platform": "web", "limit": 8}
    assert sent["key_sha256"], "the organisation key, server side"
    images = [r for r in shared.fake.state.requests if r["path"].startswith("/images/")]
    assert images == [], "the server never fetches an image for the team page"

    # Daniel searches from Claude Code: the same quota.
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
    async with gateway_with(shared, app_database_url) as (gw_app, gw):
        from_claude = await mcp_call(gw, token, "donation receipt")
        assert not from_claude.isError, text_of(from_claude)
        assert "Design searches left for your team: 1 of 3." in text_of(from_claude)
        left = (await ok(maya, "GET", status_url(team_id)))["searches_left"]
        assert left == 1, "the team page sees Claude Code's search"

        assert (
            await send(maya, "POST", search_url(team_id), {"query": "donation flow"})
        ).status_code == 200

        # The quota is used up: Maya reaches the quota message, and so does Claude Code.
        refused = await send(maya, "POST", search_url(team_id), {"query": "donation flow"})
        message = problem(refused, 429, "design_quota")
        assert message.startswith("Design quota reached. Your team has used all 3")
        assert refused.headers["cache-control"] == "no-store"
        reached = await ok(maya, "GET", status_url(team_id))
        assert (reached["state"], reached["searches_left"]) == ("quota_reached", 0)
        assert reached["message"].startswith("Design quota reached.")
        also = await mcp_call(gw, token, "donation")
        assert also.isError
        assert "design quota reached" in text_of(also)
        assert len(shared.fake.state.searches()) == 3, "refusals never reach Mobbin"

        # Metering: per person, team and event, counts only.
        await api_writer(auth).flush()
        await gw_app.state.design_gateway.usage.flush()
    async with database_of(auth).session() as db:
        rows = (await db.execute(select(DesignUsage))).scalars().all()
        counts = {(r.builder_id, r.tool, r.requests, r.refused) for r in rows}
        assert counts == {
            (maya_id, "search_flows", 1, 0),
            (maya_id, "search_screens", 1, 1),
            (daniel_id, "search_flows", 1, 1),
        }
        assert {str(r.team_id) for r in rows} == {team_id}
        assert {str(r.event_id) for r in rows} == {event_id}
        dump = " ".join(str(v) for r in rows for v in vars(r).values()).lower()
        assert "donation" not in dump, "counts only (DES-07)"
    logged = caplog.text.lower() + "".join(str(r.__dict__) for r in caplog.records).lower()
    assert "donation" not in logged, "the query never reaches a log line"


# --- who may search ----------------------------------------------------------------------------


async def test_only_the_teams_signed_in_members_may_search(
    auth: AuthHarness, people: People, shared: Shared
) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 10)
    query = {"query": "checkout"}

    stranger = await people("stranger@example.org")
    sam = await manager_of(auth, people, event_id)  # an organiser, not on the team
    for outsider in (stranger, sam):
        hidden = await send(outsider, "GET", status_url(team_id))
        missing = await send(outsider, "GET", status_url(str(uuid.uuid4())))
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json()
        problem(await send(outsider, "POST", search_url(team_id), query), 404, "not_found")

    async with auth.from_ip("192.0.2.99") as signed_out:
        problem(await send(signed_out, "GET", status_url(team_id)), 401, "not_signed_in")
        problem(await send(signed_out, "POST", search_url(team_id), query), 401, "not_signed_in")

    no_csrf = await maya.client.post(search_url(team_id), json=query)
    problem(no_csrf, 403, "csrf_failed")
    assert shared.fake.state.searches() == []

    # Every member may: the leader (not a builder), a builder and a participant.
    for email in (LEADER, DANIEL, MAYA):
        member = await people(email)
        assert (await send(member, "POST", search_url(team_id), query)).status_code == 200
    assert len(shared.fake.state.searches()) == 3

    bad = await send(maya, "POST", search_url(team_id), {"query": "x"})
    assert bad.status_code == 422, "a query of at least two characters"
    bad = await send(maya, "POST", search_url(team_id), {"query": "cart", "platform": "tv"})
    assert bad.status_code == 422


async def test_the_same_access_rules_as_claude_code(auth: AuthHarness, people: People) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await set_quota(auth, event_id, 10)
    query = {"query": "checkout"}

    # Approved, but the window opens in 30 days.
    early = await ok(maya, "GET", status_url(team_id))
    assert early["state"] == "unavailable"
    assert early["message"].startswith("The build window for Build Night Beirut has not opened")
    problem(await send(maya, "POST", search_url(team_id), query), 403, "window_not_open")

    await start_event_now(auth, event_id)
    assert (await ok(maya, "GET", status_url(team_id)))["state"] == "ready"

    # A suspended team, then a suspended person (GW-08).
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/events/{event_id}/teams/{team_id}/suspend", {})
    message = problem(await send(maya, "POST", search_url(team_id), query), 403, "team_suspended")
    assert message.startswith("Your team's access is paused by the event team.")
    await ok(sam, "POST", f"/api/events/{event_id}/teams/{team_id}/restore", {})
    assert (await send(maya, "POST", search_url(team_id), query)).status_code == 200

    daniel = await people(DANIEL)
    daniel_id = await user_id_of(auth, DANIEL)
    await ok(
        sam,
        "POST",
        f"/api/events/{event_id}/teams/{team_id}/members/{daniel_id}/suspend",
        {"reason": "test"},
    )
    problem(await send(daniel, "POST", search_url(team_id), query), 403, "builder_suspended")
    assert (await send(maya, "POST", search_url(team_id), query)).status_code == 200

    # The window closes: "event closed" (DES-05).
    await _set(
        auth,
        "UPDATE events SET window_closes_at = now() - interval '1 minute',"
        " window_closed_early_at = now() - interval '1 minute' WHERE id = :id",
        id=uuid.UUID(event_id),
    )
    closed = await ok(maya, "GET", status_url(team_id))
    assert closed == {
        "team_id": team_id,
        "state": "unavailable",
        "message": "Event closed. The build window has ended, so design inspiration is off.",
        "searches_used": None,
        "searches_limit": None,
        "searches_left": None,
    }
    problem(await send(maya, "POST", search_url(team_id), query), 403, "event_closed")


async def test_a_team_that_is_not_approved_yet(auth: AuthHarness, people: People) -> None:
    from tests.db.test_team_approval import team_with_builder

    event_id, team_id = await team_with_builder(auth, people)
    await start_event_now(auth, event_id)
    daniel = await people(DANIEL)
    pending = await ok(daniel, "GET", status_url(team_id))
    assert pending["state"] == "unavailable"
    assert (
        pending["message"] == "Design inspiration opens once your team is approved for the event."
    )
    problem(
        await send(daniel, "POST", search_url(team_id), {"query": "cart"}), 403, "team_not_approved"
    )


async def test_searching_too_fast_is_refused_with_a_wait(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch, app_database_url: str
) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 50)
    monkeypatch.setenv("PATHCREATORS_DESIGN_TEAM_REQUESTS_PER_MINUTE", "2")
    get_settings.cache_clear()
    async with fresh_api(app_database_url, maya) as (client, csrf):
        headers = {"X-CSRF-Token": csrf}
        for _ in range(2):
            response = await client.post(
                search_url(team_id), json={"query": "cart"}, headers=headers
            )
            assert response.status_code == 200, response.text
        fast = await client.post(search_url(team_id), json={"query": "cart"}, headers=headers)
        assert fast.status_code == 429
        assert fast.json()["detail"]["code"] == "design_team_rate"
        assert fast.json()["detail"]["message"].startswith("Your team is searching for design")
        assert int(fast.headers["retry-after"]) > 0


# --- the licence switch and "not set up" -------------------------------------------------------


async def test_with_the_licence_switch_off_the_page_says_why_and_nothing_reaches_mobbin(
    auth: AuthHarness,
    people: People,
    shared: Shared,
    monkeypatch: pytest.MonkeyPatch,
    app_database_url: str,
) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 10)
    monkeypatch.setenv("PATHCREATORS_INSPIRATION_WEB_SEARCH", "false")
    get_settings.cache_clear()
    async with fresh_api(app_database_url, maya) as (client, csrf):
        off = await client.get(status_url(team_id))
        assert off.status_code == 200
        assert off.json()["state"] == "off"
        assert "still confirming with Mobbin" in off.json()["message"]
        refused = await client.post(
            search_url(team_id), json={"query": "cart"}, headers={"X-CSRF-Token": csrf}
        )
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "inspiration_off"
        stranger = await client.get(status_url(str(uuid.uuid4())))
        assert stranger.status_code == 404, "membership is still checked first"
    assert shared.fake.state.requests == []


async def test_without_a_mobbin_account_the_page_says_not_set_up(
    auth: AuthHarness, people: People, app_database_url: str
) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 10)
    use_design_overrides(DesignOverrides(mobbin=UnconfiguredMobbinClient()))
    async with fresh_api(app_database_url, maya) as (client, csrf):
        status = (await client.get(status_url(team_id))).json()
        assert status["state"] == "not_set_up"
        assert status["message"].startswith("Design inspiration isn't set up for this event yet")
        refused = await client.post(
            search_url(team_id), json={"query": "cart"}, headers={"X-CSRF-Token": csrf}
        )
        assert refused.status_code == 503
        assert refused.json()["detail"]["code"] == "upstream_not_configured"


async def test_mobbin_rate_limit_pauses_and_gives_the_search_back(
    auth: AuthHarness, people: People, shared: Shared
) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 5)
    shared.fake.state.mode = "rate_limited"
    busy = await send(maya, "POST", search_url(team_id), {"query": "cart"})
    message = problem(busy, 429, "upstream_rate")
    assert "didn't count against your team's quota" in message
    assert busy.headers["retry-after"] == "7"
    shared.fake.state.mode = "ok"
    paused = await send(maya, "POST", search_url(team_id), {"query": "cart"})
    assert problem(paused, 429, "design_paused").startswith("Mobbin asked us to slow down")
    status = await ok(maya, "GET", status_url(team_id))
    assert status["searches_used"] == 0, "the failed search was given back"


async def test_marker_queries_are_never_kept(
    auth: AuthHarness, people: People, shared: Shared
) -> None:
    """Two identical searches both reach Mobbin (no cache), and nothing about either stays
    on the server's objects."""
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 5)
    marker = "zebra-" + secrets.token_hex(4)
    for _ in range(2):
        response = await send(maya, "POST", search_url(team_id), {"query": f"cart {marker}"})
        assert response.status_code == 200
    assert len(shared.fake.state.searches()) == 2, "no result cache"
    search = auth.app.state.inspiration_search
    assert marker not in repr(vars(search))
    assert marker not in repr(vars(search.gateway))


async def test_a_query_of_spaces_is_refused_and_spends_nothing(
    auth: AuthHarness, people: People, shared: Shared
) -> None:
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 5)
    for blank in ("     ", " a ", "\t \n"):
        assert (await send(maya, "POST", search_url(team_id), {"query": blank})).status_code == 422
    assert shared.fake.state.searches() == []
    assert (await ok(maya, "GET", status_url(team_id)))["searches_used"] == 0
    found = await send(maya, "POST", search_url(team_id), {"query": "  donation   flow "})
    assert found.json()["query"] == "donation flow"


async def test_a_suspension_applies_on_the_page_at_once(
    auth: AuthHarness,
    people: People,
    redis_url: str,
    monkeypatch: pytest.MonkeyPatch,
    app_database_url: str,
) -> None:
    """Access answers are cached for a minute here; the gateway's Redis listener drops them the
    moment the outbox subscriber publishes a suspension or a restore (E06.S4)."""
    event_id, team_id, maya = await participant_team(auth, people)
    await start_event_now(auth, event_id)
    await set_quota(auth, event_id, 10)
    sam = await manager_of(auth, people, event_id)
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "60")
    monkeypatch.setenv("PATHCREATORS_REDIS_URL", redis_url)
    get_settings.cache_clear()
    query = {"query": "checkout"}

    async def search(client: AsyncClient, csrf: str) -> int:
        response = await client.post(
            search_url(team_id), json=query, headers={"X-CSRF-Token": csrf}
        )
        return response.status_code

    async def soon(client: AsyncClient, csrf: str, expected: int) -> None:
        for _ in range(50):  # pub/sub is asynchronous: allow it a moment, far below a minute
            if await search(client, csrf) == expected:
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"still not {expected} after 2.5 s (the cache lasts 60 s)")

    async with fresh_api(app_database_url, maya) as (client, csrf):
        assert await search(client, csrf) == 200  # the team's status is now cached
        await ok(sam, "POST", f"/api/events/{event_id}/teams/{team_id}/suspend", {})
        await outbox.drain(database_of(auth))  # publishes the invalidation on Redis
        await soon(client, csrf, 403)
        await ok(sam, "POST", f"/api/events/{event_id}/teams/{team_id}/restore", {})
        await outbox.drain(database_of(auth))
        await soon(client, csrf, 200)
