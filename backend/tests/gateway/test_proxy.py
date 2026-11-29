"""The streaming proxy end to end, in process, against fake Anthropic upstreams (E06.S2.T3).

Ported from the E02.S1 spike's gateway tests, against the production code.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Mapping, MutableMapping
from typing import Any

import httpx2 as httpx
import pytest
from prometheus_client import REGISTRY

from pathcreators.domain.upstreams import Capabilities, UpstreamSpec, UpstreamType
from pathcreators.gateway.providers.base import (
    AdapterContext,
    StaticCredentialResolver,
    UpstreamRequest,
)
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.gateway.providers.pool import NoUpstreamAvailableError, Pool
from tests.gateway.conftest import (
    Harness,
    events,
    gateway,
    msg_body,
    tool_input,
    two_key_pool,
)


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


async def test_streams_tool_use_byte_for_byte(gw: Harness) -> None:
    r = await gw.post("/v1/messages", msg_body("MOCK:WRITE path=/work/x.txt content=hello there"))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache"
    evs = events(r.content)
    names = [n for n, _ in evs]
    assert names[0] == "message_start"
    assert names[-1] == "message_stop"
    assert "ping" in names
    assert tool_input(evs) == {"file_path": "/work/x.txt", "content": "hello there\n"}
    record = gw.usage.records[-1]
    assert record.outcome == "ok"
    assert record.complete
    assert record.upstream == "key-a"
    assert record.input_tokens == 100
    assert record.output_tokens > 0
    assert record.cache_creation_input_tokens == 7
    assert record.cache_read_input_tokens == 3
    assert record.builder_id is not None
    assert record.team_id is not None
    assert record.served_model == "claude-sonnet-4-5"
    assert record.status == 200


async def test_body_is_forwarded_exactly_when_the_model_is_unchanged(gw: Harness) -> None:
    raw = b'{"model":"claude-sonnet-4-5",  "max_tokens":5,"stream":false,"future_field":{"x":1},'
    raw += b'"messages":[{"role":"user","content":"hi"}]}'
    headers = {**gw.auth(), "content-type": "application/json"}
    r = await gw.client.post("/v1/messages", content=raw, headers=headers)
    assert r.status_code == 200
    assert gw.fakes["key-a"].bodies[-1] == raw


async def test_non_streaming_and_count_tokens(gw: Harness) -> None:
    r = await gw.post("/v1/messages", msg_body("hello", stream=False))
    assert r.status_code == 200
    assert r.json()["type"] == "message"
    assert gw.usage.records[-1].output_tokens == 20
    r = await gw.post("/v1/messages/count_tokens", {"model": "claude-sonnet-4-5", "messages": []})
    assert r.status_code == 200
    assert r.json()["input_tokens"] >= 1
    assert gw.fakes["key-a"].last["path"] == "/v1/messages/count_tokens"


async def test_builder_token_never_reaches_the_upstream(gw: Harness) -> None:
    """GW-04: Claude Code sends the token as both headers; both are replaced by the pool key."""
    headers = gw.auth(**{"x-api-key": gw.token})
    for stream in (False, True):
        r = await gw.post("/v1/messages", msg_body("hello", stream=stream), headers)
        assert r.status_code == 200
        seen = gw.fakes["key-a"].last
        assert seen["x_api_key_sha256"] == sha(gw.keys["key-a"]) != sha(gw.token)
        assert seen["authorization_present"] is False
    await gw.post("/v1/messages/count_tokens", {"model": "claude-x", "messages": []}, headers)
    assert gw.fakes["key-a"].last["x_api_key_sha256"] == sha(gw.keys["key-a"])
    # and the pool key never comes back to the device
    assert gw.keys["key-a"] not in r.text
    assert all(gw.keys["key-a"] not in v for v in r.headers.values())


async def test_x_api_key_alone_is_accepted(gw: Harness) -> None:
    r = await gw.post("/v1/messages", msg_body("hi", stream=False), {"x-api-key": gw.token})
    assert r.status_code == 200


async def test_forwards_anthropic_and_claude_code_headers_only(gw: Harness) -> None:
    extra = {
        "anthropic-beta": "b1,b2",
        "anthropic-dangerous-direct-browser-access": "true",
        "x-claude-code-session-id": "s-1",
        "x-claude-code-request-class": "subagent",
        "x-unrelated": "no",
        "cookie": "c=1",
    }
    await gw.post("/v1/messages", msg_body("hello"), gw.auth(**extra))
    h = gw.fakes["key-a"].last["headers"]
    assert h["anthropic-beta"] == "b1,b2"
    assert h["anthropic-dangerous-direct-browser-access"] == "true"
    assert h["x-claude-code-session-id"] == "s-1"
    assert h["x-claude-code-request-class"] == "subagent"
    assert h["anthropic-version"] == "2023-06-01"
    assert "x-unrelated" not in h
    assert "cookie" not in h
    assert h["accept-encoding"] == "identity"


async def test_query_string_reaches_the_upstream(gw: Harness) -> None:
    await gw.post("/v1/messages?beta=true", msg_body("hello"))
    assert gw.fakes["key-a"].last["query"] == "beta=true"
    await gw.post("/v1/messages/count_tokens?beta=true", {"model": "claude-x", "messages": []})
    assert gw.fakes["key-a"].last["query"] == "beta=true"
    await gw.post("/v1/messages", msg_body("hello"))
    assert gw.fakes["key-a"].last["query"] == ""


async def test_compressed_upstream_is_decoded_not_passed_raw(gw: Harness) -> None:
    gw.fakes["key-a"].gzip = "always"
    r = await gw.post("/v1/messages", msg_body("MOCK:WRITE path=/work/g.txt content=gz"))
    assert r.status_code == 200
    assert "content-encoding" not in r.headers
    assert tool_input(events(r.content)) == {"file_path": "/work/g.txt", "content": "gz\n"}
    r = await gw.post("/v1/messages", msg_body("hello", stream=False))
    assert r.json()["type"] == "message"


async def test_disallowed_model_is_refused_with_429() -> None:
    async with gateway(policy=RoutingPolicy(allowed_models=("claude-sonnet-*",))) as gw:
        r = await gw.post("/v1/messages", msg_body("hi", model="gpt-9"))
        assert r.status_code == 429
        assert r.headers["x-should-retry"] == "false"
        error = r.json()["error"]
        assert error["type"] == "rate_limit_error"
        assert error["pathcreators_code"] == "model_not_allowed"
        assert "claude-sonnet-*" in error["message"]
        assert gw.fakes["key-a"].requests == []


async def test_disallowed_model_is_mapped_to_the_default() -> None:
    policy = RoutingPolicy(allowed_models=("claude-sonnet-*",), default_model="claude-sonnet-4-5")
    async with gateway(policy=policy) as gw:
        r = await gw.post("/v1/messages", msg_body("hi", model="claude-opus-9", stream=False))
        assert r.status_code == 200
        assert gw.fakes["key-a"].last["model"] == "claude-sonnet-4-5"
        assert gw.usage.records[-1].requested_model == "claude-opus-9"


async def test_upstream_model_map() -> None:
    def specs(ids: Mapping[str, uuid.UUID]) -> list[UpstreamSpec]:
        return [
            UpstreamSpec(
                name="key-a",
                type=UpstreamType.ANTHROPIC_API,
                base_url="http://key-a.test",
                credential_id=ids["key-a"],
                model_map={"claude-sonnet-4-5": "claude-sonnet-4-5-20250929"},
            )
        ]

    async with gateway(specs=specs) as gw:
        r = await gw.post("/v1/messages", msg_body("hi", stream=False))
        assert r.status_code == 200
        assert gw.fakes["key-a"].last["model"] == "claude-sonnet-4-5-20250929"
        record = gw.usage.records[-1]
        assert record.requested_model == "claude-sonnet-4-5"
        assert record.served_model == "claude-sonnet-4-5-20250929"


async def test_body_over_the_limit_gets_413(monkeypatch: pytest.MonkeyPatch) -> None:
    async with gateway(max_request_bytes=4096, monkeypatch=monkeypatch) as gw:
        big = msg_body("x" * 5000)
        r = await gw.post("/v1/messages", big)
        assert r.status_code == 413
        assert r.json()["error"]["type"] == "request_too_large"
        assert r.headers["x-should-retry"] == "false"

        async def chunked() -> AsyncIterator[bytes]:  # no Content-Length: counted while reading
            for _ in range(5):
                yield b" " * 1000

        r = await gw.client.post("/v1/messages", content=chunked(), headers=gw.auth())
        assert r.status_code == 413
        assert gw.fakes["key-a"].requests == []


def test_default_limit_matches_the_edge_route() -> None:
    from pathcreators.gateway.proxy.settings import EDGE_MAX_REQUEST_BYTES, GatewayProxySettings

    assert EDGE_MAX_REQUEST_BYTES == 32 * 1024 * 1024
    assert GatewayProxySettings().gateway_max_request_bytes == EDGE_MAX_REQUEST_BYTES


async def test_invalid_json_gets_400(gw: Harness) -> None:
    for raw in (b"{not json", b"[1, 2]", b"\xff\xfe"):
        r = await gw.client.post("/v1/messages", content=raw, headers=gw.auth())
        assert r.status_code == 400
        assert r.json()["error"]["pathcreators_code"] == "invalid_json"


async def test_truncated_stream_ends_with_an_error_event(gw: Harness) -> None:
    gw.fakes["key-a"].mode = "end_without_stop"
    r = await gw.post("/v1/messages", msg_body("MOCK:WRITE path=/work/t.txt content=t"))
    evs = events(r.content)
    assert evs[-1][0] == "error"
    assert evs[-1][1]["error"]["type"] == "overloaded_error"
    assert "message_stop" not in [n for n, _ in evs]
    assert gw.usage.records[-1].outcome == "truncated"
    state = (await gw.health.states(["key-a"]))["key-a"]
    assert state.failures == 1
    assert not state.healthy(gw.health.now())


async def test_upstream_dropping_mid_stream_ends_with_an_error_event() -> None:
    async def dropping(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            yield b'event: message_start\ndata: {"type":"message_start","message":{"usage":{}}}\n\n'
            raise httpx.RemoteProtocolError("peer closed connection")

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())

    mounts = {"http://key-a.test": httpx.MockTransport(dropping)}
    async with gateway(extra_mounts=mounts) as gw:
        r = await gw.post("/v1/messages", msg_body("hello"))
        evs = events(r.content)
        assert evs[0][0] == "message_start"
        assert evs[-1][0] == "error"
        assert gw.usage.records[-1].outcome == "upstream_dropped"
        # the next request goes to the other key
        r = await gw.post("/v1/messages", msg_body("hello"))
        assert events(r.content)[-1][0] == "message_stop"
        assert gw.usage.records[-1].upstream == "key-b"


@pytest.mark.parametrize("mode", ["error500", "error429", "overloaded", "bad_key"])
async def test_fails_over_before_the_first_byte(mode: str) -> None:
    async with gateway() as gw:
        gw.fakes["key-a"].mode = mode
        r = await gw.post("/v1/messages", msg_body("MOCK:WRITE path=/work/f.txt content=f"))
        assert r.status_code == 200
        assert events(r.content)[-1][0] == "message_stop"
        record = gw.usage.records[-1]
        assert record.upstream == "key-b"
        assert record.attempts[0].startswith("key-a:")
        # the circuit is open: the next request skips key-a
        before = len(gw.fakes["key-a"].requests)
        await gw.post("/v1/messages", msg_body("hello"))
        assert len(gw.fakes["key-a"].requests) == before


async def test_connect_error_fails_over() -> None:
    async def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with gateway(extra_mounts={"http://key-a.test": httpx.MockTransport(refuse)}) as gw:
        r = await gw.post("/v1/messages", msg_body("hello", stream=False))
        assert r.status_code == 200
        assert gw.usage.records[-1].upstream == "key-b"
        assert gw.usage.records[-1].attempts[0] == "key-a:connect"


async def test_died_before_first_byte_fails_over_invisibly() -> None:
    async def dies(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            raise httpx.ReadError("reset before any byte")
            yield b""  # pragma: no cover

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())

    async with gateway(extra_mounts={"http://key-a.test": httpx.MockTransport(dies)}) as gw:
        r = await gw.post("/v1/messages", msg_body("hello"))
        assert r.status_code == 200
        assert events(r.content)[-1][0] == "message_stop"
        assert gw.usage.records[-1].upstream == "key-b"


async def test_all_upstreams_down_gives_429_try_again_later(gw: Harness) -> None:
    """Not a retryable 529 (Claude Code would retry it ~10 times): a 429 shown at once."""
    gw.fakes["key-a"].mode = gw.fakes["key-b"].mode = "error500"
    r = await gw.post("/v1/messages", msg_body("hello"))
    assert r.status_code == 429
    assert r.headers["x-should-retry"] == "false"
    assert r.headers["retry-after"] == "30"
    error = r.json()["error"]
    assert error["type"] == "rate_limit_error"
    assert error["pathcreators_code"] == "capacity_busy"
    assert "Try again in 30 seconds" in error["message"]
    assert gw.usage.records[-1].outcome == "capacity_busy"


async def test_model_not_served_fails_over_without_opening_the_circuit(gw: Harness) -> None:
    gw.fakes["key-a"].mode = "notfound404"
    r = await gw.post("/v1/messages", msg_body("hi", stream=False))
    assert r.status_code == 200
    assert gw.usage.records[-1].upstream == "key-b"
    assert (await gw.health.states(["key-a"]))["key-a"].failures == 0
    gw.fakes["key-b"].mode = "notfound404"
    r = await gw.post("/v1/messages", msg_body("hi", stream=False))
    assert r.status_code == 404  # nobody serves it: the upstream's 404, not a retryable 529


async def test_load_spreads_across_keys_in_one_tier() -> None:
    async with gateway(same_tier=True) as gw:
        for _ in range(6):
            assert (await gw.post("/v1/messages", msg_body("hi", stream=False))).status_code == 200
        served = [r.upstream for r in gw.usage.records]
        assert served.count("key-a") == 3
        assert served.count("key-b") == 3


async def test_misconfigured_upstreams_are_skipped_and_other_providers_are_off_by_default() -> None:
    """A cloud upstream without ``settings.provider`` can't serve (skipped with a reason); an
    other provider is not even tried: the default policy doesn't allow the type (D-01)."""

    def specs(ids: Mapping[str, uuid.UUID]) -> list[UpstreamSpec]:
        cloud = UpstreamSpec(
            name="vertex-1", type=UpstreamType.CLOUD_CLAUDE, base_url="https://vertex.test"
        )
        other = UpstreamSpec(
            name="oss-1", type=UpstreamType.OTHER_PROVIDER, base_url="https://oss.test"
        )
        return [cloud, other]

    async with gateway(specs=specs) as gw:
        r = await gw.post("/v1/messages", msg_body("hi"))
        assert r.status_code == 429
        assert gw.usage.records[-1].attempts == ["vertex-1:unavailable"]


async def test_tool_requests_skip_upstreams_without_tool_use() -> None:
    def specs(ids: Mapping[str, uuid.UUID]) -> list[UpstreamSpec]:
        no_tools = UpstreamSpec(
            name="key-a",
            type=UpstreamType.ANTHROPIC_API,
            base_url="http://key-a.test",
            credential_id=ids["key-a"],
            capabilities=Capabilities(tool_use=False),
        )
        return [no_tools, *two_key_pool(ids)[1:]]

    async with gateway(specs=specs) as gw:
        await gw.post("/v1/messages", msg_body("hi", tools=True))
        assert gw.usage.records[-1].upstream == "key-b"
        await gw.post("/v1/messages", msg_body("hi", tools=False))
        assert gw.usage.records[-1].upstream == "key-a"


async def test_metrics_use_the_catalog_names(gw: Harness) -> None:
    await gw.post("/v1/messages", msg_body("MOCK:WRITE path=/work/m.txt content=m"))
    await gw.post("/v1/messages", msg_body("hi"), {"x-api-key": "pcb_wrong"})

    def value(name: str, **labels: str) -> float:
        found = REGISTRY.get_sample_value(name, labels)
        return found or 0.0

    assert (
        value(
            "pathcreators_gateway_requests_total",
            gateway="ai",
            route="/v1/messages",
            status_class="2xx",
        )
        >= 1
    )
    assert (
        value(
            "pathcreators_gateway_requests_total",
            gateway="ai",
            route="/v1/messages",
            status_class="denied",
        )
        >= 1
    )
    assert value("pathcreators_gateway_time_to_first_token_seconds_count", gateway="ai") >= 1
    assert (
        value(
            "pathcreators_gateway_request_duration_seconds_count",
            gateway="ai",
            route="/v1/messages",
        )
        >= 1
    )
    assert (
        value(
            "pathcreators_gateway_upstream_requests_total",
            gateway="ai",
            upstream="key-a",
            outcome="ok",
        )
        >= 1
    )
    assert (
        value(
            "pathcreators_gateway_tokens_total",
            gateway="ai",
            model="claude-sonnet-4-5",
            direction="input",
        )
        >= 110
    )
    assert value("pathcreators_gateway_active_streams", gateway="ai") == 0


async def test_unknown_routes_answer_404_in_the_api_shape(gw: Harness) -> None:
    r = await gw.client.get("/v1/models", headers=gw.auth())
    assert r.status_code == 404
    assert r.json()["error"]["type"] == "not_found_error"


class _SlowStream(httpx.AsyncByteStream):
    """One SSE chunk, then a long wait (an answer still being generated); notes its close."""

    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b'event: message_start\ndata: {"type":"message_start","message":{"usage":{}}}\n\n'
        await asyncio.sleep(30)
        yield b""

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.parametrize("slow_on", ["http.response.start", "http.response.body"])
async def test_builder_disconnect_closes_the_upstream_and_records_usage(slow_on: str) -> None:
    """Esc in Claude Code while waiting: the upstream response is closed and the request is
    still recorded, whether or not the stream had started (review finding, ASGI 2.3)."""
    stream = _SlowStream()

    async def slow(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async with gateway(extra_mounts={"http://key-a.test": httpx.MockTransport(slow)}) as gw:
        body = json.dumps(msg_body("hello")).encode()
        messages: list[dict[str, Any]] = [
            {"type": "http.request", "body": body, "more_body": False},
            {"type": "http.disconnect"},
        ]

        async def receive() -> dict[str, Any]:
            return messages.pop(0) if len(messages) > 1 else messages[0]

        async def send(message: MutableMapping[str, Any]) -> None:
            # A slow client socket: the disconnect is noticed before the body iterator starts
            # (start) or while it is paused at its first chunk (body).
            if message["type"] == slow_on:
                await asyncio.sleep(0.05)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/v1/messages",
            "raw_path": b"/v1/messages",
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"authorization", f"Bearer {gw.token}".encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
            "client": ("127.0.0.1", 5000),
            "server": ("gateway.test", 80),
            "state": {},
        }
        await asyncio.wait_for(gw.app(scope, receive, send), timeout=10)
        assert stream.closed
        assert gw.usage.records[-1].outcome == "client_disconnected"


async def test_plain_http_upstreams_are_refused_outside_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    specs = [
        UpstreamSpec(name="plain", type=UpstreamType.ANTHROPIC_API, base_url="http://api.x.test"),
        UpstreamSpec(name="local", type=UpstreamType.ANTHROPIC_API, base_url="http://127.0.0.1:1"),
        UpstreamSpec(name="tls", type=UpstreamType.ANTHROPIC_API, base_url="https://api.x.test"),
    ]
    async with httpx.AsyncClient() as client:
        ctx = AdapterContext(client=client, credentials=StaticCredentialResolver({}))
        hosts = frozenset({"api.x.test", "127.0.0.1"})
        pool = Pool(specs, ctx, MemoryHealthStore(), require_https=True, anthropic_hosts=hosts)
        assert isinstance(pool.adapters["plain"], Exception)
        assert not isinstance(pool.adapters["local"], Exception)
        assert not isinstance(pool.adapters["tls"], Exception)
        # Deployed, an Anthropic key upstream must point at an allowlisted host (E06.S7).
        strict = Pool(specs, ctx, MemoryHealthStore(), require_https=True)
        assert "other_provider" in str(strict.adapters["tls"])
        relaxed = Pool(specs, ctx, MemoryHealthStore())
        assert not isinstance(relaxed.adapters["plain"], Exception)


async def test_a_refused_key_is_reread_on_the_next_try() -> None:
    class Forgetting(StaticCredentialResolver):
        def __init__(self, secrets: Mapping[uuid.UUID, str]) -> None:
            super().__init__(secrets)
            self.forgotten: list[uuid.UUID] = []

        def forget(self, credential_id: uuid.UUID) -> None:
            self.forgotten.append(credential_id)

    ids = {"key-a": uuid.uuid4()}
    resolver = Forgetting({ids["key-a"]: "sk-wrong-key-for-the-fake"})

    async def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"type": "error", "error": {"type": "authentication_error"}}
        )

    async with httpx.AsyncClient(
        mounts={"http://key-a.test": httpx.MockTransport(unauthorized)}
    ) as c:
        spec = UpstreamSpec(
            name="key-a",
            type=UpstreamType.ANTHROPIC_API,
            base_url="http://key-a.test",
            credential_id=ids["key-a"],
        )
        pool = Pool([spec], AdapterContext(client=c, credentials=resolver), MemoryHealthStore())
        raw = json.dumps(msg_body("hi", stream=False)).encode()
        request = UpstreamRequest("/v1/messages", raw, json.loads(raw), {})
        with pytest.raises(NoUpstreamAvailableError):
            await pool.dispatch(request)
    assert resolver.forgotten == [ids["key-a"]]


async def test_a_stream_cut_mid_event_ends_with_a_clean_error_event() -> None:
    """The partial event is held back, so the client never sees half an event glued to the
    gateway's error event: everything it receives parses."""

    async def cut(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            yield b'event: message_start\ndata: {"type":"message_start","message":{"usage":{}}}\n\n'
            yield b'event: content_block_delta\ndata: {"type":"content_block_del'  # then EOF

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())

    async with gateway(extra_mounts={"http://key-a.test": httpx.MockTransport(cut)}) as gw:
        r = await gw.post("/v1/messages", msg_body("hello"))
        assert b"content_block_del" not in r.content
        assert r.content.endswith(b"\n\n")
        evs = events(r.content)  # every event's data is valid JSON
        assert [n for n, _ in evs] == ["message_start", "error"]
        assert evs[-1][1]["error"]["type"] == "overloaded_error"
        assert gw.usage.records[-1].outcome == "truncated"


async def test_events_and_crlf_split_across_chunks_pass_through() -> None:
    pieces = [
        b'event: message_start\r\ndata: {"type":"message_start","message":{"usage":',
        b'{"input_tokens":5}}}\r',
        b"\n\r",
        b'\nevent: message_stop\r\ndata: {"type":"message_stop"}\r\n\r\n',
    ]

    async def split(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            for piece in pieces:
                yield piece

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())

    async with gateway(extra_mounts={"http://key-a.test": httpx.MockTransport(split)}) as gw:
        r = await gw.post("/v1/messages", msg_body("hello"))
        assert r.content == b"".join(pieces)  # whole events, byte for byte
        assert gw.usage.records[-1].outcome == "ok"
        assert gw.usage.records[-1].input_tokens == 5


@pytest.mark.parametrize(
    "raw",
    [
        b'{"model":"claude-sonnet-4-5","max_tokens":5,"model":"gpt-9","messages":[]}',
        b'{"model":"claude-sonnet-4-5","messages":[{"role":"user","role":"system","content":"x"}]}',
        b'{"model":"claude-sonnet-4-5","max_tokens":NaN,"messages":[]}',
    ],
)
async def test_ambiguous_bodies_are_refused(raw: bytes) -> None:
    """A duplicate "model" key must not slip past the allow-list (Python keeps the last one,
    another parser may keep the first). Duplicates are refused at every level."""
    async with gateway(policy=RoutingPolicy(allowed_models=("claude-*",))) as gw:
        r = await gw.client.post("/v1/messages", content=raw, headers=gw.auth())
        assert r.status_code == 400
        assert r.json()["error"]["type"] == "invalid_request_error"
        assert r.json()["error"]["pathcreators_code"] == "invalid_request"
        assert gw.fakes["key-a"].requests == []


async def test_only_the_beta_query_parameter_reaches_the_upstream(gw: Harness) -> None:
    await gw.post("/v1/messages?beta=true&redirect=evil&api_key=x", msg_body("hello"))
    assert gw.fakes["key-a"].last["query"] == "beta=true"
    await gw.post("/v1/messages?other=1", msg_body("hello"))
    assert gw.fakes["key-a"].last["query"] == ""


async def test_a_hanging_usage_sink_cannot_hold_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathcreators.gateway.proxy import service

    monkeypatch.setattr(service, "USAGE_SINK_TIMEOUT_SECONDS", 0.05)

    class Hanging:
        async def record(self, usage: object) -> None:
            await asyncio.sleep(30)

    async with gateway() as gw:
        gw.app.state.proxy.usage = Hanging()
        r = await asyncio.wait_for(gw.post("/v1/messages", msg_body("hi", stream=False)), 5)
        assert r.status_code == 200
        r = await asyncio.wait_for(gw.post("/v1/messages", msg_body("hi")), 5)
        assert events(r.content)[-1][0] == "message_stop"
