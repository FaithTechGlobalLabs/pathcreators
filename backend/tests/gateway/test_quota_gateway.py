"""Metering and quota enforcement through the real gateway app (E06.S3.T1, T3, T4).

The gateway runs in process with the access stub, an in-memory quota store and the fake
Anthropic upstreams. The database-backed path is ``tests/db/test_metering_db.py``; Redis is
``tests/db/test_quota_redis.py``; the real Claude Code CLI is ``test_claude_code_quota.py``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, MutableMapping
from typing import Any

import httpx2 as httpx
import pytest
from prometheus_client import REGISTRY

from pathcreators.domain.pricing.prices import (
    DEFAULT_PRICE_BOOK,
    WEB_SEARCH_MICROS,
    TokenUsage,
    cost_micros,
)
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.providers.sse import sse_event
from pathcreators.gateway.proxy.usage import UsageRecord
from pathcreators.gateway.quota.service import QuotaSource, StaticQuotaSource
from pathcreators.gateway.quota.store import MemoryQuotaStore
from pathcreators.settings import get_settings
from tests.gateway.conftest import events, gateway, msg_body
from tests.gateway.quota_support import quotas_for


def quotas(**limits: Any) -> Callable[[StubAccess], QuotaSource]:
    return lambda stub: quotas_for(stub, **limits)


def priced(record: UsageRecord) -> int:
    price = DEFAULT_PRICE_BOOK.price_for(record.served_model)
    return cost_micros(
        TokenUsage(
            record.input_tokens,
            record.output_tokens,
            record.cache_creation_input_tokens,
            record.cache_read_input_tokens,
        ),
        price,
    )


def only_team(stub: StubAccess) -> Any:
    return next(iter(stub.builders.values())).team_id


async def test_streamed_final_usage_is_metered_and_priced() -> None:
    store = MemoryQuotaStore()
    async with gateway(quotas=quotas(), quota_store=store) as h:
        r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a.txt content=hello there"))
        assert r.status_code == 200
        assert events(r.content)[-1][0] == "message_stop"
        record = h.usage.records[-1]
        # message_start said output_tokens=1; the final message_delta carries the real count.
        assert record.output_tokens > 1
        assert (record.input_tokens, record.cache_creation_input_tokens) == (100, 7)
        assert record.cache_read_input_tokens == 3
        assert record.cost_micros == priced(record) > 0
        assert record.price_ref == "default"
        assert record.quota_lease is not None
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert live.used_micros == record.cost_micros
        assert live.in_flight == 0, "settled: the lease is released"


async def test_buffered_usage_is_priced_too() -> None:
    async with gateway(quotas=quotas(), quota_store=MemoryQuotaStore()) as h:
        r = await h.post(
            "/v1/messages", msg_body("MOCK:WRITE path=/w/a.txt content=x", stream=False)
        )
        assert r.status_code == 200
        record = h.usage.records[-1]
        assert (record.input_tokens, record.output_tokens) == (100, 20)
        assert record.cost_micros == priced(record)


async def test_the_quota_gauge_is_emitted_for_alerts() -> None:
    async with gateway(quotas=quotas(budget_usd=1.0), quota_store=MemoryQuotaStore()) as h:
        await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a.txt content=x"))
        team = only_team(h.stub)
        event = next(iter(h.stub.builders.values())).event_id
        value = REGISTRY.get_sample_value(
            "pathcreators_team_quota_used_ratio",
            {"event": str(event), "team": str(team), "quota": "ai_cost"},
        )
        assert value is not None
        assert 0 < value < 1
        assert value == pytest.approx(h.usage.records[-1].cost_micros / 1_000_000, abs=1e-4)


async def test_team_quota_reached_is_a_clear_429_and_costs_no_upstream_call() -> None:
    async with gateway(quotas=quotas(budget_usd=0.0001), quota_store=MemoryQuotaStore()) as h:
        first = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a.txt content=x"))
        assert first.status_code == 200  # 100 micro-dollars: this one request uses it up
        calls = sum(len(f.requests) for f in h.fakes.values())
        r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/b.txt content=y"))
        assert r.status_code == 429
        assert r.headers["x-should-retry"] == "false"
        assert "retry-after" not in r.headers
        error = r.json()["error"]
        assert error["type"] == "rate_limit_error"
        assert error["pathcreators_code"] == "quota_exhausted"
        assert error["message"].startswith("PathCreators: team quota reached.")
        assert "Demo Build Night" in error["message"]
        assert sum(len(f.requests) for f in h.fakes.values()) == calls
        assert h.usage.records[-1].outcome == "denied:quota_exhausted"


async def test_the_event_spend_cap_is_enforced_when_it_is_lower() -> None:
    """A manager lowered the event's cap below the team's budget: the cap wins, live."""
    async with gateway(quotas=quotas(budget_usd=40.0), quota_store=MemoryQuotaStore()) as h:
        source = h.app.state.proxy.access.steps[-1].source
        assert isinstance(source, StaticQuotaSource)
        team = only_team(h.stub)
        source.set(team, spend_cap_micros=50)
        await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a.txt content=x"))
        r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a.txt content=x"))
        assert r.status_code == 429
        assert r.json()["error"]["pathcreators_code"] == "spend_cap_reached"
        assert "spend cap" in r.json()["error"]["message"]


async def test_token_and_request_limits_from_the_event_defaults() -> None:
    async with gateway(quotas=quotas(request_limit=1), quota_store=MemoryQuotaStore()) as h:
        assert (
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        ).status_code == 200
        r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        assert r.json()["error"]["pathcreators_code"] == "quota_requests"
    async with gateway(quotas=quotas(token_limit=50), quota_store=MemoryQuotaStore()) as h:
        assert (
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        ).status_code == 200
        r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        assert r.json()["error"]["pathcreators_code"] == "quota_tokens"
        assert "team quota reached" in r.json()["error"]["message"]


async def test_rate_limited_requests_say_when_to_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    async with gateway(
        quotas=quotas(rate_per_minute=60, burst=1), quota_store=MemoryQuotaStore()
    ) as h:
        assert (
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        ).status_code == 200
        r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        assert r.status_code == 429
        assert r.headers["retry-after"] == "1"
        assert r.headers["x-should-retry"] == "true", "Claude Code waits and retries by itself"
        assert r.json()["error"]["pathcreators_code"] == "rate_limited"
        assert "Try again in 1 second." in r.json()["error"]["message"]

    monkeypatch.setenv("PATHCREATORS_QUOTA_RATE_LIMIT_CLIENT_RETRY", "false")
    get_settings.cache_clear()
    try:
        async with gateway(
            quotas=quotas(rate_per_minute=60, burst=1), quota_store=MemoryQuotaStore()
        ) as h:
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
            r = await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
            assert r.headers["x-should-retry"] == "false"
            assert r.headers["retry-after"] == "1"
    finally:
        get_settings.cache_clear()


async def test_count_tokens_is_checked_but_never_counted() -> None:
    store = MemoryQuotaStore()
    async with gateway(quotas=quotas(rate_per_minute=1, burst=1), quota_store=store) as h:
        r = await h.post("/v1/messages/count_tokens", msg_body("hi", stream=False))
        assert r.status_code == 200
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert (live.used_requests, live.in_flight) == (0, 0)
        # ... and the one bucket token is still there for a real request.
        assert (
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        ).status_code == 200


async def test_count_tokens_is_rate_limited_per_team() -> None:
    """F-02 (threat model; E14.S1's xfail): count_tokens reaches the shared upstream pool, so
    a team looping it is refused by a bucket of its own, not passed through unlimited."""
    store = MemoryQuotaStore()
    async with gateway(quotas=quotas(rate_per_minute=1, burst=1), quota_store=store) as h:
        statuses = [
            (await h.post("/v1/messages/count_tokens", msg_body("hi", stream=False))).status_code
            for _ in range(10)
        ]
        assert statuses[0] == 200
        assert set(statuses[1:]) == {429}
        # Its own bucket: the team's one model call is still there.
        assert (
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x"))
        ).status_code == 200


async def test_a_request_refused_after_admission_releases_its_place() -> None:
    store = MemoryQuotaStore()
    async with gateway(quotas=quotas(), quota_store=store) as h:
        r = await h.client.post("/v1/messages", content=b"{not json", headers=h.auth())
        assert r.status_code == 400
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert live.in_flight == 0
        assert live.reserved_micros == 0


async def test_a_team_without_a_quota_is_told_it_is_being_set_up() -> None:
    async with gateway(
        quotas=lambda stub: StaticQuotaSource(), quota_store=MemoryQuotaStore()
    ) as h:
        r = await h.post("/v1/messages", msg_body("hi"))
        assert r.status_code == 429
        assert r.json()["error"]["pathcreators_code"] == "quota_not_ready"
        assert r.headers["retry-after"] == "60"


async def test_load_spreads_across_upstream_keys_under_quota() -> None:
    """GW-06: the pool round-robins the same-tier keys while quotas are enforced."""
    async with gateway(same_tier=True, quotas=quotas(), quota_store=MemoryQuotaStore()) as h:
        for i in range(8):
            r = await h.post("/v1/messages", msg_body(f"MOCK:WRITE path=/w/{i} content=x"))
            assert r.status_code == 200
        served = {name: len(fake.requests) for name, fake in h.fakes.items()}
        assert served == {"key-a": 4, "key-b": 4}
        assert {r.upstream for r in h.usage.records} == {"key-a", "key-b"}


async def test_mixed_costs_cheap_history_then_an_expensive_burst_stays_in_budget() -> None:
    """Haiku first (the team's average cost is tiny), then ten Opus requests at once near
    the end of the budget: each is admitted against the others' conservative reservations and
    then holds an Opus-sized estimate, so the team ends within its budget, not ten requests
    over (the bound in ``store.py``)."""
    store = MemoryQuotaStore()
    async with gateway(quotas=quotas(budget_usd=0.01), quota_store=store) as h:
        for i in range(3):
            body = msg_body(f"MOCK:WRITE path=/w/h{i} content=x", model="claude-haiku-5-5")
            assert (await h.post("/v1/messages", body)).status_code == 200
        team = only_team(h.stub)
        before = await store.usage(team)
        assert before is not None
        assert before.used_micros < 200, "Haiku requests cost almost nothing"
        for fake in h.fakes.values():
            fake.chunk_delay = 0.02  # slow streams, so all ten overlap
        replies = await asyncio.gather(
            *(
                h.post("/v1/messages", msg_body(f"MOCK:WRITE path=/w/o{i} content=x",
                                                 model="claude-opus-5-5"))
                for i in range(10)
            )
        )  # fmt: skip
        served = [r for r in replies if r.status_code == 200]
        assert served, "at least one Opus request goes through"
        refused = {r.json()["error"]["pathcreators_code"] for r in replies if r.status_code != 200}
        assert refused <= {"quota_finishing", "quota_exhausted"}
        live = await store.usage(team)
        assert live is not None
        assert live.used_micros <= 10_000, f"overshoot: {live.used_micros} > 10000"
        assert (live.in_flight, live.reserved_micros) == (0, 0)


async def test_the_reservation_follows_the_model_once_it_is_known() -> None:
    """Admission holds a conservative amount (unknown model); the top-up sets it to the
    model's estimate: small for Haiku, Opus-sized for Opus."""
    store = MemoryQuotaStore()
    held: dict[str, int] = {}
    async with gateway(quotas=quotas(), quota_store=store) as h:
        for model in ("claude-haiku-5-5", "claude-opus-5-5"):
            await h.post("/v1/messages", msg_body("MOCK:WRITE path=/w/a content=x", model=model))
            held[model] = h.usage.records[-1].quota_reserved_micros
    assert held["claude-haiku-5-5"] < held["claude-opus-5-5"]
    assert held["claude-haiku-5-5"] == 1_000, "the minimum reservation"


async def test_requests_no_upstream_served_are_given_back() -> None:
    """Every upstream fails: the builder gets "capacity busy", and the request is not taken
    from the team's request limit (in Redis and in the database alike)."""
    store = MemoryQuotaStore()
    async with gateway(quotas=quotas(), quota_store=store) as h:
        for fake in h.fakes.values():
            fake.mode = "error500"
        r = await h.post("/v1/messages", msg_body("hi"))
        assert r.json()["error"]["pathcreators_code"] == "capacity_busy"
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert (live.used_requests, live.in_flight) == (0, 0)


class _SlowSSE(httpx.AsyncByteStream):
    """A complete answer, one event every ``gap`` seconds (no buffering in between)."""

    def __init__(self, events: list[bytes], gap: float) -> None:
        self.events = events
        self.gap = gap

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for event in self.events:
            yield event
            await asyncio.sleep(self.gap)


def _answer(text: str, *, final: bool = True) -> list[bytes]:
    out = [
        sse_event(
            "message_start",
            {"type": "message_start", "message": {"model": "claude-opus-5-5",
                                                  "usage": {"input_tokens": 100}}},
        )
    ]  # fmt: skip
    for i in range(0, len(text), 8):
        out.append(
            sse_event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": text[i : i + 8]},
                },
            )
        )
    if final:
        out.append(
            sse_event("message_delta", {"type": "message_delta", "usage": {"output_tokens": 9}})
        )
        out.append(sse_event("message_stop", {"type": "message_stop"}))
    return out


def _slow_upstream(events: list[bytes], gap: float) -> dict[str, httpx.AsyncBaseTransport]:
    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=_SlowSSE(events, gap)
        )

    return {
        "http://key-a.test": httpx.MockTransport(reply),
        "http://key-b.test": httpx.MockTransport(reply),
    }


async def test_a_long_stream_renews_its_lease(monkeypatch: pytest.MonkeyPatch) -> None:
    renewals: list[str] = []

    class Counting(MemoryQuotaStore):
        async def renew(self, team_id: Any, lease: str, lease_seconds: int) -> bool:
            renewals.append(lease)
            return await super().renew(team_id, lease, lease_seconds)

    monkeypatch.setenv("PATHCREATORS_QUOTA_LEASE_RENEW_SECONDS", "1")
    get_settings.cache_clear()
    try:
        async with gateway(
            quotas=quotas(),
            quota_store=Counting(),
            extra_mounts=_slow_upstream(_answer("x" * 64), gap=0.3),
        ) as h:
            assert (await h.post("/v1/messages", msg_body("hello"))).status_code == 200
            assert renewals, "the stream lasted over a second and renewed its lease"
            assert set(renewals) == {h.usage.records[-1].quota_lease}
    finally:
        get_settings.cache_clear()


def _slow_message(delay: float) -> dict[str, httpx.AsyncBaseTransport]:
    """A non-streaming answer that takes ``delay`` seconds to arrive (a long think)."""

    async def reply(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(delay)
        message = {
            "id": "msg_slow", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": "done"}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 5},
        }  # fmt: skip
        return httpx.Response(200, json=message)

    return {"http://key-a.test": httpx.MockTransport(reply),
            "http://key-b.test": httpx.MockTransport(reply)}  # fmt: skip


async def test_a_slow_non_streaming_request_renews_its_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """E14.S6 R-22: only streams renewed their lease, so a non-streaming request that
    outlived it (120 s) lost its concurrency slot and reservation before it settled, and a
    second request got in past ``max_concurrent``. Renewal now runs while the answer is
    awaited, whatever kind of request it is."""
    renewals: list[str] = []

    class Counting(MemoryQuotaStore):
        async def renew(self, team_id: Any, lease: str, lease_seconds: int) -> bool:
            renewals.append(lease)
            return await super().renew(team_id, lease, lease_seconds)

    monkeypatch.setenv("PATHCREATORS_QUOTA_LEASE_RENEW_SECONDS", "1")
    get_settings.cache_clear()
    store = Counting()
    try:
        async with gateway(
            quotas=quotas(), quota_store=store, extra_mounts=_slow_message(2.5)
        ) as h:
            r = await h.post("/v1/messages", msg_body("think hard", stream=False))
            assert r.status_code == 200
            record = h.usage.records[-1]
            assert len(renewals) >= 2, "the request took 2.5 s and renewed every second"
            assert set(renewals) == {record.quota_lease}
            live = await store.usage(only_team(h.stub))
            assert live is not None
            assert live.in_flight == 0, "the renewer stops once the request settles"
            await asyncio.sleep(1.2)
            count = len(renewals)
            await asyncio.sleep(1.2)
            assert len(renewals) == count, "no renewal outlives its request"
    finally:
        get_settings.cache_clear()


async def test_web_searches_in_a_stream_are_charged() -> None:
    """F-11: the final ``message_delta`` reports ``server_tool_use.web_search_requests``."""
    events = [
        *_answer("found it", final=False),
        sse_event(
            "message_delta",
            {"type": "message_delta", "usage": {"output_tokens": 9,
                                                 "server_tool_use": {"web_search_requests": 2}}},
        ),
        sse_event("message_stop", {"type": "message_stop"}),
    ]  # fmt: skip
    store = MemoryQuotaStore()
    async with gateway(
        quotas=quotas(), quota_store=store, extra_mounts=_slow_upstream(events, 0)
    ) as h:
        assert (
            await h.post("/v1/messages", msg_body("search", model="claude-opus-5-5"))
        ).status_code == 200
        record = h.usage.records[-1]
        assert record.web_search_requests == 2
        price = DEFAULT_PRICE_BOOK.price_for("claude-opus-5-5")
        assert record.cost_micros == cost_micros(TokenUsage(100, 9), price) + 2 * WEB_SEARCH_MICROS
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert live.used_micros == record.cost_micros


class _StartThenWait(httpx.AsyncByteStream):
    """``message_start``, then an answer still being generated."""

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield sse_event("message_start", {"type": "message_start", "message": {"usage": {}}})
        await asyncio.sleep(30)


async def test_a_request_abandoned_before_its_first_byte_is_charged_its_reservation() -> None:
    """F-11: the builder presses Esc while the answer is still being prepared. The upstream
    has read the whole prompt, but no usage ever reaches us: charge the reservation."""

    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=_StartThenWait()
        )

    store = MemoryQuotaStore()
    mounts = {"http://key-a.test": httpx.MockTransport(reply)}
    async with gateway(quotas=quotas(), quota_store=store, extra_mounts=mounts) as h:
        body = json.dumps(msg_body("hello", model="claude-opus-5-5")).encode()
        messages: list[dict[str, Any]] = [
            {"type": "http.request", "body": body, "more_body": False},
            {"type": "http.disconnect"},
        ]

        async def receive() -> dict[str, Any]:
            return messages.pop(0) if len(messages) > 1 else messages[0]

        async def send(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                await asyncio.sleep(0.05)  # the disconnect is seen before the stream starts

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "POST", "scheme": "http",
            "path": "/v1/messages", "raw_path": b"/v1/messages", "query_string": b"",
            "root_path": "", "client": ("127.0.0.1", 5000), "server": ("gateway.test", 80),
            "state": {},
            "headers": [
                (b"authorization", f"Bearer {h.token}".encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }  # fmt: skip
        await asyncio.wait_for(h.app(scope, receive, send), timeout=10)
        record = h.usage.records[-1]
        assert record.outcome == "client_disconnected"
        assert record.abandoned is True
        assert record.quota_reserved_micros > 0
        assert record.cost_micros == record.quota_reserved_micros
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert (live.used_micros, live.in_flight) == (record.cost_micros, 0)


async def test_a_stream_cut_before_its_final_usage_is_charged_far_past_the_reservation() -> None:
    """E14.S6 R-21: the answer streams 20,000 tokens of text, then ends without its final
    usage. The reservation assumed at most 4,096 output tokens; the charge is the estimate
    (capped only by ``max_tokens``), so cutting a stream short is no discount."""
    store = MemoryQuotaStore()
    text = "z" * 80_000  # about 20,000 tokens
    async with gateway(
        quotas=quotas(),
        quota_store=store,
        extra_mounts=_slow_upstream(_answer(text, final=False), 0),
    ) as h:
        body = msg_body("hello", model="claude-opus-5-5")
        body["max_tokens"] = 64_000
        r = await h.post("/v1/messages", body)
        assert r.status_code == 200
        record = h.usage.records[-1]
        assert record.outcome == "truncated"
        assert record.output_estimated is True
        assert record.output_tokens == 20_000
        price = DEFAULT_PRICE_BOOK.price_for("claude-opus-5-5")
        assert record.cost_micros == cost_micros(TokenUsage(100, 20_000), price)
        assert record.cost_micros > 4 * record.quota_reserved_micros
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert (live.used_micros, live.in_flight) == (record.cost_micros, 0)

        body["max_tokens"] = 5_000  # the estimate can't exceed what the model may produce
        await h.post("/v1/messages", body)
        capped = h.usage.records[-1]
        assert capped.output_tokens == 5_000
        assert capped.cost_micros == cost_micros(TokenUsage(100, 5_000), price)


async def test_an_esc_mid_stream_is_charged_on_an_estimate_capped_by_max_tokens() -> None:
    """The builder presses Esc while the answer streams: no final usage ever arrives, so the
    output is estimated from the streamed text (about 4 characters a token), charged, and
    marked as an estimate; the lease is released."""
    store = MemoryQuotaStore()
    text = "y" * 400  # about 100 tokens
    async with gateway(
        quotas=quotas(),
        quota_store=store,
        extra_mounts=_slow_upstream(_answer(text, final=False) + [b": wait\n\n"] * 100, 0.01),
    ) as h:
        body = json.dumps(msg_body("hello", model="claude-opus-5-5")).encode()
        sent: list[dict[str, Any]] = []
        received = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive() -> dict[str, Any]:
            if received:
                return received.pop()
            # Disconnect once some of the answer went out (Esc in Claude Code).
            while sum(1 for m in sent if m["type"] == "http.response.body") < 55:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
            return {"type": "http.disconnect"}

        async def send(message: MutableMapping[str, Any]) -> None:
            sent.append(dict(message))

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "POST", "scheme": "http",
            "path": "/v1/messages", "raw_path": b"/v1/messages", "query_string": b"",
            "root_path": "", "client": ("127.0.0.1", 5000), "server": ("gateway.test", 80),
            "state": {},
            "headers": [
                (b"authorization", f"Bearer {h.token}".encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }  # fmt: skip
        await asyncio.wait_for(h.app(scope, receive, send), timeout=10)
        record = h.usage.records[-1]
        assert record.outcome == "client_disconnected"
        assert record.output_estimated is True
        assert record.output_tokens == 100
        price = DEFAULT_PRICE_BOOK.price_for("claude-opus-5-5")
        assert record.cost_micros == cost_micros(TokenUsage(100, 100), price)
        live = await store.usage(only_team(h.stub))
        assert live is not None
        assert (live.used_micros, live.in_flight) == (record.cost_micros, 0)
