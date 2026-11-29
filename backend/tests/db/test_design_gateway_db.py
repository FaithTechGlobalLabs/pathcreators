"""E10.S1 end to end on Postgres: a real builder token from the device flow, the gateway's
default database-backed access pipeline (window, suspension, E13.S1's close), the event's
design quota (EVT-01), batched metering, the team page and the console overview's design
column, and the personal-data hooks. Mobbin is the fake REST API (the real client).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import select, text

from pathcreators.db.settings import DatabaseSettings
from pathcreators.design_gateway.limits import MemoryDesignLimiter
from pathcreators.design_gateway.personal_data import (
    design_usage_retention,
    export_design_usage,
)
from pathcreators.design_gateway.wiring import DesignOverrides
from pathcreators.domain.upstreams import StaticUpstreamSource
from pathcreators.domain.users.service import find_user_by_email
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.metering.design import (
    DesignUsageWriter,
    Outcome,
    event_requests_used,
    team_requests_used,
)
from pathcreators.gateway.metering.models import DesignUsage
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, approved_team, auth, clock, sign_in_creator
from tests.db.test_metering_db import database_of
from tests.db.test_team_approval import manager_of
from tests.db.test_teams_api import DANIEL, People, ok, people, send, start_event_now
from tests.design_gateway.support import text_of
from tests.fakes.mobbin.testing import FakeMobbin

__all__ = ["auth", "clock", "people"]

BASE = "http://gw.test"


class Gateway:
    def __init__(self, app: Any, fake: FakeMobbin) -> None:
        self.app = app
        self.fake = fake

    @property
    def writer(self) -> DesignUsageWriter:
        usage = self.app.state.design_gateway.usage
        assert isinstance(usage, DesignUsageWriter)
        return usage

    def client(self, token: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.asgi),
            base_url=BASE,
            headers={"Authorization": f"Bearer {token}"},
        )

    asgi: Any = None

    async def call(self, token: str, tool: str, args: dict[str, Any]) -> types.CallToolResult:
        async with (
            self.client(token) as client,
            streamable_http_client(f"{BASE}/design/mcp", http_client=client) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            return await session.call_tool(tool, args)


@asynccontextmanager
async def gateway_on(
    app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Gateway]:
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
            gw = Gateway(app, fake)
            gw.asgi = manager.app
            yield gw
    finally:
        await http.aclose()
        get_settings.cache_clear()


async def user_id_of(auth: AuthHarness, email: str) -> uuid.UUID:
    async with database_of(auth).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        return user.id


async def _set(auth: AuthHarness, sql: str, **params: Any) -> None:
    async with database_of(auth).session() as db:
        await db.execute(text(sql), params)
        await db.commit()


async def test_design_inspiration_end_to_end(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event_id, team_id = await approved_team(auth, people)
    await start_event_now(auth, event_id)
    await _set(
        auth, "UPDATE events SET quota_design_requests = 2 WHERE id = :id", id=uuid.UUID(event_id)
    )
    daniel = await people(DANIEL)
    daniel_id = await user_id_of(auth, DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]

    async with gateway_on(app_database_url, monkeypatch) as gw:
        # Checkout inspiration, with the event's quota of 2.
        found = await gw.call(token, "search_screens", {"query": "checkout"})
        assert not found.isError, text_of(found)
        assert "Checkout screen 1" in text_of(found)
        assert "Design searches left for your team: 1 of 2." in text_of(found)
        assert not (await gw.call(token, "search_flows", {"query": "checkout"})).isError
        refused = await gw.call(token, "search_screens", {"query": "checkout"})
        assert refused.isError
        assert text_of(refused).startswith("PathCreators: design quota reached.")
        assert len(gw.fake.state.searches()) == 2

        await gw.writer.flush()
        async with database_of(auth).session() as db:
            rows = (await db.execute(select(DesignUsage))).scalars().all()
            assert {(r.tool, r.requests, r.refused) for r in rows} == {
                ("search_screens", 1, 1),
                ("search_flows", 1, 0),
            }
            assert {str(r.team_id) for r in rows} == {team_id}
            assert {str(r.event_id) for r in rows} == {event_id}
            assert all(r.builder_id == daniel_id for r in rows)
            assert all(r.results > 0 for r in rows if r.requests)
            assert await team_requests_used(db, uuid.UUID(team_id)) == 2
            assert await event_requests_used(db, uuid.UUID(event_id)) == 2
            dump = " ".join(str(v) for r in rows for v in vars(r).values()).lower()
            assert "checkout" not in dump, "counts only (DES-07)"

        # The team page and the console overview's design column (OPS-01).
        page = await ok(daniel, "GET", f"/api/design-usage/teams/{team_id}")
        assert (page["status"], page["percent_used"]) == ("reached", 100)
        assert (page["searches_used"], page["searches_limit"]) == (2, 2)
        assert page["searches_refused"] == 1
        assert page["message"].startswith("Your team has used all 2 design searches")
        sam = await manager_of(auth, people, event_id)
        listing = await ok(sam, "GET", f"/api/design-usage/events/{event_id}/teams")
        assert [t["team_id"] for t in listing["teams"]] == [team_id]
        overview = await ok(sam, "GET", f"/api/console-overview/events/{event_id}")
        (team,) = [t for t in overview["teams"] if t["team_id"] == team_id]
        assert team["design"] == {
            "status": "reached",
            "percent_used": 100,
            "limiting": "requests",
            "used_usd": 0.0,
            "budget_usd": 0.0,
            "spend_cap_usd": team["ai"]["spend_cap_usd"],
        }

        # A manager raises the event's design quota: allowed again (within the cache time).
        await _set(
            auth,
            "UPDATE events SET quota_design_requests = 5 WHERE id = :id",
            id=uuid.UUID(event_id),
        )
        gw.app.state.design_gateway.quotas._cache.clear()
        assert not (await gw.call(token, "search_screens", {"query": "cart"})).isError

        # Suspending the team stops it at once (E06.S4).
        await ok(sam, "POST", f"/api/events/{event_id}/teams/{team_id}/suspend", {})
        paused = await gw.call(token, "search_screens", {"query": "cart"})
        assert paused.isError
        assert "paused" in text_of(paused), text_of(paused)
        await ok(sam, "POST", f"/api/events/{event_id}/teams/{team_id}/restore", {})

        # The window closes: "event closed" (DES-05).
        await _set(
            auth,
            "UPDATE events SET window_closes_at = now() - interval '1 minute',"
            " window_closed_early_at = now() - interval '1 minute' WHERE id = :id",
            id=uuid.UUID(event_id),
        )
        closed = await gw.call(token, "search_screens", {"query": "cart"})
        assert closed.isError
        assert "event closed" in text_of(closed), text_of(closed)


async def test_who_sees_a_teams_design_usage(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await approved_team(auth, people)
    stranger = await people("stranger@example.org")
    hidden = await send(stranger, "GET", f"/api/design-usage/teams/{team_id}")
    missing = await send(stranger, "GET", f"/api/design-usage/teams/{uuid.uuid4()}")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    listing = await send(stranger, "GET", f"/api/design-usage/events/{event_id}/teams")
    assert listing.status_code == 403
    daniel = await people(DANIEL)
    mine = await ok(daniel, "GET", f"/api/design-usage/teams/{team_id}")
    assert (mine["status"], mine["searches_used"]) == ("ok", 0)


async def test_the_live_counter_is_seeded_from_the_database(
    auth: AuthHarness, people: People, clock: Clock, app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """After a Redis restart (no counter), the gateway picks up where the database is."""
    event_id, team_id = await approved_team(auth, people)
    await start_event_now(auth, event_id)
    await _set(
        auth, "UPDATE events SET quota_design_requests = 3 WHERE id = :id", id=uuid.UUID(event_id)
    )
    daniel = await people(DANIEL)
    daniel_id = await user_id_of(auth, DANIEL)
    async with database_of(auth).session() as db:
        now = datetime.now(UTC)
        db.add(
            DesignUsage(
                event_id=uuid.UUID(event_id),
                team_id=uuid.UUID(team_id),
                builder_id=daniel_id,
                tool="search_screens",
                requests=3,
                first_used_at=now,
                last_used_at=now,
            )
        )
        await db.commit()
    async with auth.from_ip("192.0.2.10") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
    async with gateway_on(app_database_url, monkeypatch) as gw:
        refused = await gw.call(token, "search_screens", {"query": "checkout"})
        assert refused.isError
        assert "design quota reached" in text_of(refused)
        async with gw.client(token) as client:
            status = (await client.get("/design/status")).json()
        assert (status["searches_used"], status["searches_left"]) == (3, 0)


async def test_counts_add_up_across_flushes_and_survive_a_deleted_builder(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await approved_team(auth, people)
    await people(DANIEL)
    daniel_id = await user_id_of(auth, DANIEL)
    writer = DesignUsageWriter(database_of(auth).session, flush_seconds=60)
    event, team = uuid.UUID(event_id), uuid.UUID(team_id)

    def add(builder: uuid.UUID, tool: str, outcome: Outcome, results: int = 0) -> None:
        writer.add(
            event_id=event,
            team_id=team,
            builder_id=builder,
            tool=tool,
            outcome=outcome,
            results=results,
        )

    for _ in range(2):
        add(daniel_id, "search_screens", "served", 6)
    add(daniel_id, "search_screens", "failed")
    assert await writer.flush()
    add(daniel_id, "search_screens", "refused")
    add(uuid.uuid4(), "search_flows", "served", 2)
    assert await writer.flush(), "an unknown builder's counts are kept without the builder"
    async with database_of(auth).session() as db:
        rows = {
            (r.tool, r.builder_id is not None): (r.requests, r.failed, r.refused, r.results)
            for r in (await db.execute(select(DesignUsage))).scalars()
        }
    assert rows == {("search_screens", True): (2, 1, 1, 12), ("search_flows", False): (1, 0, 0, 2)}


async def test_personal_data_export_and_retention(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await approved_team(auth, people)
    await people(DANIEL)
    daniel_id = await user_id_of(auth, DANIEL)
    writer = DesignUsageWriter(database_of(auth).session)
    writer.add(
        event_id=uuid.UUID(event_id),
        team_id=uuid.UUID(team_id),
        builder_id=daniel_id,
        tool="search_screens",
        outcome="served",
        results=4,
    )
    await writer.flush()
    async with database_of(auth).session() as db:
        (row,) = await export_design_usage(db, daniel_id)
        assert (row["tool"], row["searches"], row["results"]) == ("search_screens", 1, 4)
        assert await design_usage_retention(db, datetime.now(UTC)) == 0, "event not over"
        later = datetime.now(UTC) + timedelta(days=400)
        assert await design_usage_retention(db, later) == 1
        await db.commit()
        assert await export_design_usage(db, daniel_id) == []
        assert await team_requests_used(db, uuid.UUID(team_id)) == 1, "team counts stay"
