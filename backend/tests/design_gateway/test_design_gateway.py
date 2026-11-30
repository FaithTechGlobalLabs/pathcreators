"""The design gateway in the real gateway app, through the official MCP client (E10.S1.T1-T3).

The MCP endpoint is the production code path (``create_app``); access lookups are the stub,
Mobbin is the fake REST API (its real client, with a generated key).
"""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from mcp import types
from mcp.shared.exceptions import McpError

from pathcreators.design_gateway.limits import (
    DesignLimiterUnavailableError,
    DesignLimits,
    MemoryDesignLimiter,
)
from pathcreators.gateway.access.pipeline import EventWindow, TeamStatus
from pathcreators.observability.catalog import gateway_metrics, quota_metrics
from tests.design_gateway.support import DesignHarness, design_gateway, text_of


async def test_unknown_callers_get_401_and_cant_list_tools() -> None:
    async with design_gateway() as h:
        for token in (None, "pcb_not-a-real-token"):
            async with h.asgi_client(token) as client:
                r = await client.post(
                    "/design/mcp",
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={"accept": "application/json, text/event-stream"},
                )
            assert r.status_code == 401
            assert r.headers["www-authenticate"].startswith("Bearer")
            assert "creator login" in r.json()["error"]["message"]
            assert "search_screens" not in r.text
        with pytest.raises(Exception):  # noqa: B017,PT011 - the SDK wraps the 401 in its own errors
            async with h.session("pcb_not-a-real-token"):
                pass


async def test_tools_are_listed_with_the_builder_token() -> None:
    async with design_gateway() as h, h.session() as session:
        info = session.get_server_capabilities()
        assert info is not None
        assert info.tools is not None
        tools = {t.name: t for t in (await session.list_tools()).tools}
        # The design tools, and the team-environment tools on the same server (E10.S2).
        assert set(tools) == {
            "search_screens",
            "search_flows",
            "team_profile",
            "app_url",
            "deploy_status",
            "app_logs",
        }
        assert tools["search_screens"].annotations is not None
        assert tools["search_screens"].annotations.readOnlyHint is True
        assert tools["search_screens"].inputSchema["required"] == ["query"]


async def test_checkout_inspiration_comes_back_with_images() -> None:
    """The demo's first half: ask for checkout screens and see results."""
    async with design_gateway(quota=20) as h:
        result = await h.call("search_screens", {"query": "checkout", "limit": 6})
        assert not result.isError, text_of(result)
        text = text_of(result)
        assert text.startswith('Mobbin screens for "checkout" (web, 6 results)')
        assert "1. Checkout screen 1 — Lumen Pay (image below)" in text
        assert "Image: http://fake-mobbin.invalid/images/" in text
        assert "don't copy these images into the app" in text
        assert "Design searches left for your team: 19 of 20." in text
        images = [b for b in result.content if isinstance(b, types.ImageContent)]
        assert len(images) == 4, "design_images_per_search"
        assert all(b.mimeType == "image/png" for b in images)
        assert base64.b64decode(images[0].data).startswith(b"\x89PNG")
        assert h.usage.total("requests") == 1
        assert h.usage.total("results") == 6
        (key,) = h.usage.counts
        assert key[0] == h.team_id
        assert key[2] == "search_screens"


async def test_flows_are_searched_too() -> None:
    async with design_gateway() as h:
        result = await h.call("search_flows", {"query": "donation", "platform": "ios"})
        assert not result.isError, text_of(result)
        assert 'Mobbin flows for "donation" (ios, 4 results)' in text_of(result)
        assert "3 screens" in text_of(result)
        assert h.mobbin.state.searches()[0]["body"]["platform"] == "ios"


async def test_bad_arguments_are_refused_before_anything_is_spent() -> None:
    async with design_gateway() as h:
        for args in ({}, {"query": "x"}, {"query": "checkout", "limit": 99}, {"query": "a" * 300}):
            result = await h.call("search_screens", args)
            assert result.isError, args
        assert h.mobbin.state.searches() == []
        assert h.usage.counts == {}


async def test_blank_or_one_letter_queries_are_refused_before_the_quota() -> None:
    """The schema's minLength counts spaces: "  a " and "   " pass it. They are stripped and
    refused before a search is taken from the team's quota."""
    async with design_gateway(quota=1) as h:
        for query in ("   ", " a ", "\t\nb  "):
            result = await h.call("search_screens", {"query": query})
            assert result.isError, query
            assert "too short" in result.content[0].text  # type: ignore[union-attr]
        assert h.mobbin.state.searches() == []
        assert h.usage.counts == {}
        # The team's one search is still there, and spaces around a real query don't matter.
        ok = await h.call("search_screens", {"query": "  checkout   page "})
        assert not ok.isError
        assert [s["body"]["query"] for s in h.mobbin.state.searches()] == ["checkout page"]


async def test_the_design_quota_runs_out_with_a_clear_message() -> None:
    """The demo's second half: exhaust the design quota and see a clear message."""
    async with design_gateway(quota=2) as h:
        for _ in range(2):
            assert not (await h.call("search_screens", {"query": "checkout"})).isError
        refused = await h.call("search_screens", {"query": "checkout"})
        assert refused.isError
        assert text_of(refused).startswith(
            "PathCreators: design quota reached. Your team has used all 2 of its design "
            "searches for this event."
        )
        assert len(h.mobbin.state.searches()) == 2, "refused before Mobbin"
        assert h.usage.total("refused") == 1
        ratio = quota_metrics().used.labels(
            event=str(h.event_id), team=str(h.team_id), quota="design_requests"
        )
        assert ratio._value.get() == 1.0
        # Every builder of the team shares it.
        other = h.builder()
        assert (await h.call("search_flows", {"query": "x y"}, token=other)).isError


async def test_an_event_without_design_searches() -> None:
    async with design_gateway(quota=0) as h:
        refused = await h.call("search_screens", {"query": "checkout"})
        assert refused.isError
        assert "This event gives teams no design searches" in text_of(refused)


async def test_the_team_rate_says_when_to_try_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_DESIGN_TEAM_REQUESTS_PER_MINUTE", "1")
    from pathcreators.settings import get_settings

    get_settings.cache_clear()
    try:
        async with design_gateway() as h:
            assert not (await h.call("search_screens", {"query": "checkout"})).isError
            refused = await h.call("search_screens", {"query": "checkout"})
            assert refused.isError
            assert "searching for design inspiration too fast" in text_of(refused)
            assert "Try again in" in text_of(refused)
    finally:
        get_settings.cache_clear()


ACCESS = {
    "closed": "PathCreators design inspiration: event closed. The build window has ended",
    "not_open": "PathCreators: the build window for Build Night Beirut has not opened yet.",
    "team_suspended": "PathCreators design inspiration: your team's access is paused",
    "builder_suspended": "PathCreators design inspiration: your access is paused",
    "not_approved": "PathCreators design inspiration: your team is not approved",
    "left_team": "PathCreators design inspiration: you are no longer a builder on this team",
}


def _apply(h: DesignHarness, situation: str) -> None:
    now = datetime.now(UTC)
    window = h.stub.windows[h.event_id]
    if situation == "closed":
        h.stub.windows[h.event_id] = EventWindow(window.name, now - timedelta(hours=3), now)
    elif situation == "not_open":
        h.stub.windows[h.event_id] = EventWindow(
            window.name, now + timedelta(days=1), now + timedelta(days=2)
        )
    elif situation == "team_suspended":
        h.stub.teams[h.team_id] = TeamStatus(approved=True, suspended=True)
    elif situation == "not_approved":
        h.stub.teams[h.team_id] = TeamStatus(approved=False)
    else:
        builder = next(iter(h.stub.builders.values()))
        if situation == "builder_suspended":
            builder.suspended = True
        else:
            builder.on_team = False


@pytest.mark.parametrize("situation", list(ACCESS))
async def test_the_ai_gateway_checks_apply_with_design_words(situation: str) -> None:
    """DES-03/DES-05: the same checks; each refusal is a tool error Claude Code shows. The
    session itself still connects (a valid token), so the builder reads the reason."""
    async with design_gateway() as h:
        _apply(h, situation)
        async with h.session() as session:
            names = {t.name for t in (await session.list_tools()).tools}
            assert {"search_screens", "search_flows"} <= names
            result = await session.call_tool("search_screens", {"query": "checkout"})
            # E10.S2: the team tools on this server get the same refusal, in AI-gateway words.
            team = await session.call_tool("deploy_status", {})
        assert team.isError
        assert text_of(team).startswith("PathCreators:"), text_of(team)
        assert "design inspiration" not in text_of(team)
        assert result.isError
        assert text_of(result).startswith(ACCESS[situation]), text_of(result)
        assert h.mobbin.state.searches() == []
        assert h.usage.counts == {}, "nothing counted"


async def test_suspending_mid_session_applies_to_the_next_search() -> None:
    async with design_gateway() as h, h.session() as session:
        assert not (await session.call_tool("search_screens", {"query": "checkout"})).isError
        h.stub.teams[h.team_id] = TeamStatus(approved=True, suspended=True)
        refused = await session.call_tool("search_screens", {"query": "checkout"})
        assert refused.isError
        assert "paused" in text_of(refused)


@pytest.mark.parametrize(
    ("mode", "says"),
    [
        ("rate_limited", "Mobbin is busy (every team shares FaithTech's account). Try again in 7"),
        ("bad_key", "Mobbin rejected FaithTech's organisation account (the key is invalid"),
        ("no_plan", "the plan doesn't include API access"),
        ("error500", "Mobbin didn't answer properly (HTTP 500)"),
    ],
)
async def test_mobbin_failures_are_explained_and_not_charged(mode: str, says: str) -> None:
    async with design_gateway(quota=5) as h:
        h.mobbin.state.mode = mode
        result = await h.call("search_screens", {"query": "checkout"})
        assert result.isError
        assert says in text_of(result)
        assert "didn't count against your team's quota" in text_of(result)
        assert h.mobbin.key not in text_of(result)
        assert await h.limiter.used(h.team_id) == 0, "given back"
        assert h.usage.total("failed") == 1
        assert h.usage.total("requests") == 0


async def test_a_mobbin_429_pauses_every_team() -> None:
    async with design_gateway() as h:
        h.mobbin.state.mode = "rate_limited"
        await h.call("search_screens", {"query": "checkout"})
        h.mobbin.state.mode = "ok"
        other_team = h.stub.add_team()
        token = h.builder(team_id=other_team)
        paused = await h.call("search_screens", {"query": "checkout"}, token=token)
        assert paused.isError
        assert "Mobbin asked us to slow down" in text_of(paused)
        assert len(h.mobbin.state.searches()) == 1, "nobody called Mobbin while paused"


async def test_status_says_how_many_searches_are_left() -> None:
    async with design_gateway(quota=3) as h:
        await h.call("search_screens", {"query": "checkout"})
        async with h.asgi_client(h.token) as client:
            r = await client.get("/design/status")
            assert r.status_code == 200
            assert r.json() == {
                "status": "ok",
                "searches_used": 1,
                "searches_limit": 3,
                "searches_left": 2,
                "mobbin": "mobbin",
            }
            assert r.headers["cache-control"] == "no-store"
        async with h.asgi_client("pcb_nope") as client:
            assert (await client.get("/design/status")).status_code == 401
        h.stub.teams[h.team_id] = TeamStatus(approved=True, suspended=True)
        async with h.asgi_client(h.token) as client:
            r = await client.get("/design/status")
            assert r.status_code == 429
            assert r.json()["error"]["pathcreators_code"] == "team_suspended"
        assert len(h.mobbin.state.searches()) == 1, "status never calls Mobbin"


class BrokenLimiter(MemoryDesignLimiter):
    async def admit(self, team_id: uuid.UUID, limits: DesignLimits):  # type: ignore[no-untyped-def]
        raise DesignLimiterUnavailableError("ConnectionError")


async def test_limits_down_fails_open_locally() -> None:
    async with design_gateway(limiter=BrokenLimiter()) as h:
        result = await h.call("search_screens", {"query": "checkout"})
        assert not result.isError, "local and test fail open (error logged)"


async def test_limits_down_fails_closed_when_deployed() -> None:
    async with design_gateway(limiter=BrokenLimiter()) as h:
        h.gateway.fail_open = False
        result = await h.call("search_screens", {"query": "checkout"})
        assert result.isError
        assert "can't check your team's design quota right now" in text_of(result)
        assert h.mobbin.state.searches() == []


async def test_metrics_follow_the_catalogue() -> None:
    requests = gateway_metrics().requests
    served = requests.labels(gateway="design", route="search_screens", status_class="2xx")
    denied = requests.labels(gateway="design", route="search_screens", status_class="denied")
    before = (served._value.get(), denied._value.get())
    async with design_gateway(quota=1) as h:
        await h.call("search_screens", {"query": "checkout"})
        await h.call("search_screens", {"query": "checkout"})
    after = (served._value.get(), denied._value.get())
    assert (after[0] - before[0], after[1] - before[1]) == (1, 1)
    capacity = gateway_metrics().upstream_capacity_used.labels(upstream="mobbin")
    assert 0 < capacity._value.get() <= 1


async def test_an_unknown_tool_is_an_error() -> None:
    async with design_gateway() as h:
        try:
            result = await h.call("delete_everything", {})
        except McpError:
            return
        assert result.isError
