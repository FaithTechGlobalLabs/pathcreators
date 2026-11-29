"""Graceful draining on SIGTERM (E14.S2.T1): readiness fails, in-flight streams finish up to a
bound, the rest end with a retryable error event, every quota lease is settled, then exit.

The real ``DrainingServer`` (uvicorn) runs here on a port the OS picks (port 0), with the fake
upstream in process, so the test sees what Envoy would: TCP connections, a listening socket
that closes, ``connection: close``.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager

from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.gateway.providers.sse import sse_event
from pathcreators.gateway.proxy.drain import (
    Drain,
    DrainingServer,
    DrainMiddleware,
    StreamDrainedError,
    current,
    install,
)
from pathcreators.gateway.proxy.serve import build_server
from pathcreators.gateway.quota.store import MemoryQuotaStore
from pathcreators.settings import get_settings
from tests.gateway.conftest import MemoryUsageSink, events, msg_body
from tests.gateway.quota_support import quotas_for


@pytest.fixture(autouse=True)
def no_installed_drain() -> Any:
    """Each test starts and ends with no process drain installed."""
    install(None)
    yield
    install(None)


class _SlowSSE(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes], gap: float) -> None:
        self.chunks = chunks
        self.gap = gap

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk
            await asyncio.sleep(self.gap)


def answer(deltas: int) -> list[bytes]:
    out = [
        sse_event(
            "message_start",
            {"type": "message_start", "message": {"model": "claude-sonnet-4-5",
                                                  "usage": {"input_tokens": 50}}},
        )
    ]  # fmt: skip
    for _ in range(deltas):
        delta = {"type": "text_delta", "text": "abcd"}
        out.append(
            sse_event(
                "content_block_delta",
                {"type": "content_block_delta", "index": 0, "delta": delta},
            )
        )
    out.append(sse_event("message_delta", {"type": "message_delta", "usage": {"output_tokens": 9}}))
    out.append(sse_event("message_stop", {"type": "message_stop"}))
    return out


@dataclass
class Running:
    server: DrainingServer
    url: str
    token: str
    usage: MemoryUsageSink
    store: MemoryQuotaStore
    team_id: uuid.UUID
    task: asyncio.Task[None]


def gateway_app(
    deltas: int,
    gap: float,
    store: MemoryQuotaStore | None = None,
    usage: MemoryUsageSink | None = None,
) -> tuple[Any, str, MemoryUsageSink, MemoryQuotaStore]:
    token = "pcb_" + secrets.token_urlsafe(18)
    stub = StubAccess.with_one_builder(token)
    key = "sk-fake-" + secrets.token_hex(12)
    credential = uuid.uuid4()

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/count_tokens"):
            return httpx.Response(200, json={"input_tokens": 12})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_SlowSSE(answer(deltas), gap),
        )

    usage = usage or MemoryUsageSink()
    store = store or MemoryQuotaStore()
    app = create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource(
            [
                UpstreamSpec(
                    name="key-a",
                    type=UpstreamType.ANTHROPIC_API,
                    base_url="http://key-a.test",
                    credential_id=credential,
                )
            ]
        ),
        credentials=StaticCredentialResolver({credential: key}),
        policies=StaticPolicySource(RoutingPolicy()),
        usage=usage,
        health=MemoryHealthStore(),
        http_client=lambda: httpx.AsyncClient(
            mounts={"http://key-a.test": httpx.MockTransport(reply)}, timeout=10
        ),
        quotas=quotas_for(stub),
        quota_store=store,
    )
    app.state.stub = stub
    return app, token, usage, store


@asynccontextmanager
async def running(
    monkeypatch: pytest.MonkeyPatch,
    *,
    deltas: int,
    gap: float,
    propagation: float,
    bound: float,
    cutoff: float = 2.0,
    store: MemoryQuotaStore | None = None,
    usage: MemoryUsageSink | None = None,
) -> AsyncIterator[Running]:
    monkeypatch.setenv("PATHCREATORS_GATEWAY_DRAIN_PROPAGATION_SECONDS", str(propagation))
    monkeypatch.setenv("PATHCREATORS_GATEWAY_DRAIN_SECONDS", str(bound))
    monkeypatch.setenv("PATHCREATORS_GATEWAY_DRAIN_CUTOFF_SECONDS", str(cutoff))
    get_settings.cache_clear()
    app, token, usage, store = gateway_app(deltas, gap, store, usage)
    server = build_server(host="127.0.0.1", port=0, app=app)  # the OS picks a free port
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(10):
            while not server.started:  # noqa: ASYNC110 - uvicorn exposes a flag, not an event
                await asyncio.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        team_id = next(iter(app.state.stub.builders.values())).team_id
        yield Running(server, f"http://127.0.0.1:{port}", token, usage, store, team_id, task)
    finally:
        server.should_exit = True
        async with asyncio.timeout(30):
            await task
        get_settings.cache_clear()


def auth(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}", "anthropic-version": "2023-06-01"}


def connection_refused(url: str) -> bool:
    host, port = url.removeprefix("http://").split(":")
    with socket.socket() as s:
        s.settimeout(1)
        try:
            s.connect((host, int(port)))
        except OSError:
            return True
    return False


async def until(condition: Any, seconds: float = 5.0) -> None:
    async with asyncio.timeout(seconds):
        while not condition():  # noqa: ASYNC110 - polling server state from outside
            await asyncio.sleep(0.02)


async def read_rest(chunks: AsyncIterator[bytes]) -> bytes:
    body = b""
    async for chunk in chunks:
        body += chunk
    return body


async def test_a_stream_in_flight_at_sigterm_finishes_and_new_connections_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running(monkeypatch, deltas=40, gap=0.1, propagation=0.5, bound=20) as gw:
        async with httpx.AsyncClient(base_url=gw.url, timeout=20) as client:
            assert (await client.get("/readyz")).status_code == 200
            async with client.stream(
                "POST", "/v1/messages", json=msg_body("hi"), headers=auth(gw.token)
            ) as r:
                assert r.status_code == 200
                chunks = r.aiter_raw()
                body = await anext(chunks)
                gw.server.should_exit = True  # what SIGTERM does
                rest = asyncio.create_task(read_rest(chunks))
                await until(lambda: gw.server.drain.draining)
                # Draining: readiness fails, and every response asks to close the connection.
                async with httpx.AsyncClient(base_url=gw.url, timeout=5) as probe:
                    ready = await probe.get("/readyz")
                    assert (ready.status_code, ready.json()) == (503, {"status": "draining"})
                    assert ready.headers["connection"] == "close"
                    # Still answering in the propagation window (a proxy that is behind).
                    late = await probe.post(
                        "/v1/messages/count_tokens", json=msg_body("x"), headers=auth(gw.token)
                    )
                    assert late.status_code == 200
                # Then the socket closes, while the stream still runs.
                await until(lambda: connection_refused(gw.url))
                assert not rest.done()
                body += await rest
        evs = events(body)
        assert evs[-1][0] == "message_stop", "the stream ran to its end"
        assert not any(name == "error" for name, _ in evs)
        await asyncio.wait_for(gw.task, timeout=10)  # then the process exits
    assert gw.server.report is not None
    assert gw.server.report.ended_at_bound == 0
    streamed = [r for r in gw.usage.records if r.route == "/v1/messages"]
    assert [r.outcome for r in streamed] == ["ok"]
    live = await gw.store.usage(gw.team_id)
    assert live is not None
    assert live.in_flight == 0, "every lease settled before exit"


async def test_a_stream_still_open_at_the_bound_ends_with_a_retryable_error_and_settles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running(monkeypatch, deltas=400, gap=0.05, propagation=0.2, bound=1.0) as gw:
        async with (
            httpx.AsyncClient(base_url=gw.url, timeout=20) as client,
            client.stream("POST", "/v1/messages", json=msg_body("hi"), headers=auth(gw.token)) as r,
        ):
            body = b""
            async for chunk in r.aiter_raw():
                if not body:
                    gw.server.should_exit = True
                body += chunk
        await asyncio.wait_for(gw.task, timeout=10)
    evs = events(body)
    name, data = evs[-1]
    assert name == "error"
    assert data["error"]["type"] == "overloaded_error"  # Claude Code retries this
    assert "restarting" in data["error"]["message"]
    assert sum(1 for n, _ in evs if n == "content_block_delta") < 400
    assert gw.server.report is not None
    assert gw.server.report.ended_at_bound == 1
    assert gw.server.report.left_after_cutoff == 0
    record = next(r for r in gw.usage.records if r.route == "/v1/messages")
    assert record.outcome == "drained"
    assert record.output_estimated is True  # charged for what streamed
    live = await gw.store.usage(gw.team_id)
    assert live is not None
    assert live.in_flight == 0, "the cut stream's lease was released"
    assert live.used_micros == record.cost_micros > 0


async def test_the_drain_ends_at_once_when_nothing_is_in_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running(monkeypatch, deltas=1, gap=0.01, propagation=0.1, bound=30) as gw:
        async with httpx.AsyncClient(base_url=gw.url, timeout=5) as client:
            r = await client.post("/v1/messages", json=msg_body("hi"), headers=auth(gw.token))
            assert events(r.content)[-1][0] == "message_stop"
        gw.server.should_exit = True
        await asyncio.wait_for(gw.task, timeout=5)  # far less than the 30 s bound
    assert gw.server.report is not None
    assert gw.server.report.seconds < 2


async def test_leases_keep_renewing_while_a_stream_drains(monkeypatch: pytest.MonkeyPatch) -> None:
    renewed: list[float] = []

    class Counting(MemoryQuotaStore):
        async def renew(self, team_id: Any, lease: str, lease_seconds: int) -> bool:
            renewed.append(asyncio.get_running_loop().time())
            return await super().renew(team_id, lease, lease_seconds)

    monkeypatch.setenv("PATHCREATORS_QUOTA_LEASE_RENEW_SECONDS", "1")
    async with running(
        monkeypatch, deltas=30, gap=0.1, propagation=0.1, bound=20, store=Counting()
    ) as gw:
        async with (
            httpx.AsyncClient(base_url=gw.url, timeout=20) as client,
            client.stream("POST", "/v1/messages", json=msg_body("hi"), headers=auth(gw.token)) as r,
        ):
            body = b""
            async for chunk in r.aiter_raw():
                if not body:
                    drain_started = asyncio.get_running_loop().time()
                    gw.server.should_exit = True
                body += chunk
        await asyncio.wait_for(gw.task, timeout=10)
    assert events(body)[-1][0] == "message_stop"
    assert any(t > drain_started for t in renewed), "renewed during the drain"
    live = await gw.store.usage(gw.team_id)
    assert live is not None
    assert live.in_flight == 0


async def test_draining_middleware_and_readyz_in_process() -> None:
    drain = Drain()
    install(drain)  # what serve.build_server does before the app starts
    app, token, _, _ = gateway_app(2, 0.0)
    async with LifespanManager(DrainMiddleware(app, drain)) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            ok = await client.get("/readyz")
            assert ok.status_code == 200
            assert "connection" not in ok.headers
            r = await client.post("/v1/messages", json=msg_body("hi"), headers=auth(token))
            assert events(r.content)[-1][0] == "message_stop"
            assert drain.in_flight == 0
            assert app.state.proxy.drain is drain  # the proxy service picked it up
            drain.begin()
            ready = await client.get("/readyz")
            assert (ready.status_code, ready.json()) == (503, {"status": "draining"})
            assert ready.headers["connection"] == "close"
            assert (await client.get("/healthz")).status_code == 200  # alive, just not ready


async def test_a_hanging_lifespan_shutdown_is_cut_at_its_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chart's grace-period check counts LIFESPAN_SECONDS for the lifespan shutdown; a
    flush that hangs must not keep the process past it."""
    from contextlib import asynccontextmanager

    import uvicorn
    from starlette.applications import Starlette

    from pathcreators.gateway.proxy import drain as drain_module

    monkeypatch.setattr(drain_module, "LIFESPAN_SECONDS", 0.5)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        yield
        await asyncio.sleep(3600)  # a flush that never ends

    app = Starlette(lifespan=lifespan)
    drain = Drain()
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, lifespan="on")
    server = DrainingServer(config, drain, propagation_seconds=0, drain_seconds=0, cutoff_seconds=0)
    task = asyncio.create_task(server.serve())
    await until(lambda: server.started)
    started = asyncio.get_running_loop().time()
    server.should_exit = True
    await asyncio.wait_for(task, timeout=10)
    assert asyncio.get_running_loop().time() - started < 3


async def test_design_gateway_requests_are_waited_for_too() -> None:
    drain = Drain()
    seen: list[int] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.append(drain.in_flight)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    middleware = DrainMiddleware(app, drain)

    async def send(message: Any) -> None:
        return None

    async def receive() -> Any:
        return {"type": "http.request", "body": b"", "more_body": False}

    for path in ("/design/mcp", "/v1/messages", "/healthz"):
        await middleware({"type": "http", "path": path}, receive, send)
    assert seen == [1, 1, 0]
    assert drain.in_flight == 0


async def test_a_silent_stream_is_cut_at_the_bound_even_if_it_waited_before_the_drain() -> None:
    drain = Drain()
    gate = asyncio.Event()

    async def chunks() -> AsyncIterator[bytes]:
        yield b"one"
        await gate.wait()  # an upstream that goes quiet
        yield b"two"

    it = aiter(chunks())
    assert await drain.next_chunk(it) == b"one"
    waiting = asyncio.create_task(drain.next_chunk(it))  # waiting before any drain
    await asyncio.sleep(0.05)
    drain.begin()
    await asyncio.sleep(0.05)
    assert not waiting.done()
    drain.expire()
    with pytest.raises(StreamDrainedError):
        await asyncio.wait_for(waiting, timeout=1)
    with pytest.raises(StreamDrainedError):
        await drain.next_chunk(aiter(chunks()))  # after the bound, no new waits


async def test_a_second_signal_stops_the_drain_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import signal

    async with running(monkeypatch, deltas=400, gap=0.05, propagation=0.1, bound=60) as gw:
        async with (
            httpx.AsyncClient(base_url=gw.url, timeout=20) as client,
            client.stream("POST", "/v1/messages", json=msg_body("hi"), headers=auth(gw.token)) as r,
        ):
            chunks = r.aiter_raw()
            body = await anext(chunks)
            gw.server.handle_exit(signal.SIGTERM, None)
            rest = asyncio.create_task(read_rest(chunks))
            await until(lambda: gw.server.drain.draining)
            started = asyncio.get_running_loop().time()
            gw.server.handle_exit(signal.SIGTERM, None)  # again: stop now
            # uvicorn re-raises captured signals when it exits; not in a test process.
            gw.server._captured_signals.clear()
            body += await asyncio.wait_for(rest, timeout=10)
        await asyncio.wait_for(gw.task, timeout=10)
        assert asyncio.get_running_loop().time() - started < 10  # not the 60 s bound
    assert gw.server.report is not None
    assert gw.server.report.aborted is True
    name, data = events(body)[-1]
    assert (name, data["error"]["type"]) == ("error", "overloaded_error")


async def test_exit_waits_for_a_cut_streams_usage_record(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow usage sink (lease settlement) outlasts the cutoff: the process still waits for it
    before the lifespan shutdown closes Redis and the database."""

    class Slow(MemoryUsageSink):
        async def record(self, usage: Any) -> None:
            await asyncio.sleep(1.5)
            await super().record(usage)

    async with running(
        monkeypatch, deltas=400, gap=0.05, propagation=0.1, bound=0.5, cutoff=0.2, usage=Slow()
    ) as gw:
        async with (
            httpx.AsyncClient(base_url=gw.url, timeout=20) as client,
            client.stream("POST", "/v1/messages", json=msg_body("hi"), headers=auth(gw.token)) as r,
        ):
            async for _ in r.aiter_raw():
                gw.server.should_exit = True
        await asyncio.wait_for(gw.task, timeout=20)
        assert gw.server.report is not None
        assert gw.server.report.left_after_cutoff == 1
        assert [r.outcome for r in gw.usage.records if r.route == "/v1/messages"] == ["drained"]
        live = await gw.store.usage(gw.team_id)
        assert live is not None
        assert live.in_flight == 0


def test_the_server_is_configured_for_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_GATEWAY_KEEP_ALIVE_SECONDS", "90")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.42.0.0/16")
    get_settings.cache_clear()
    try:
        app, *_ = gateway_app(1, 0.0)
        server = build_server(host="127.0.0.1", port=0, app=app)
        assert server.config.timeout_keep_alive == 90
        assert server.config.proxy_headers is True
        assert server.config.forwarded_allow_ips == "10.42.0.0/16"
        assert server.config.access_log is False
        assert server.drain is current()
        assert isinstance(server.config.app, DrainMiddleware)
        assert server.drain_seconds == 180.0
        assert server.cutoff_seconds == 15.0
        assert server.config.timeout_graceful_shutdown == 5
    finally:
        get_settings.cache_clear()


def test_upstream_pool_keeps_idle_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathcreators.gateway.providers.settings import GatewayProviderSettings
    from pathcreators.gateway.proxy.settings import GatewayProxySettings
    from pathcreators.gateway.proxy.upstream_client import upstream_client

    client = upstream_client(
        GatewayProviderSettings(gateway_upstream_max_connections=200),
        GatewayProxySettings(
            gateway_upstream_max_keepalive_connections=500,
            gateway_upstream_keepalive_expiry_seconds=30,
        ),
    )
    pool = client._transport._pool  # type: ignore[attr-defined]
    assert pool._max_keepalive_connections == 200  # never more than the connection cap
    assert pool._keepalive_expiry == 30
    asyncio.run(client.aclose())


async def test_the_server_uninstalls_its_drain_on_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    async with running(monkeypatch, deltas=1, gap=0.01, propagation=0.0, bound=1) as gw:
        assert current() is gw.server.drain
        gw.server.should_exit = True
        await asyncio.wait_for(gw.task, timeout=5)
    assert current() is not gw.server.drain
    assert not current().draining


def test_gateway_app_uses_the_tuned_upstream_client(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathcreators.gateway.proxy import serve

    seen: list[Any] = []

    def factory(**kw: Any) -> str:
        seen.append(kw)
        return "app"

    monkeypatch.setattr(serve, "create_app", factory)
    import logging

    monkeypatch.setattr(logging.getLogger("httpx2"), "level", logging.NOTSET)
    assert serve.gateway_app() == "app"
    assert logging.getLogger("httpx2").level == logging.WARNING
    monkeypatch.setattr(logging.getLogger("httpx2"), "level", logging.NOTSET)
    serve.quiet_http_client_logs("DEBUG")  # troubleshooting: left alone
    assert logging.getLogger("httpx2").level == logging.NOTSET
    serve.quiet_http_client_logs("ERROR")
    assert logging.getLogger("httpx2").level == logging.ERROR
    client = seen[0]["http_client"]()
    assert client._transport._pool._keepalive_expiry == 30
    asyncio.run(client.aclose())


def test_json_of_the_restart_message_is_clean() -> None:
    from pathcreators.gateway.proxy.errors import GATEWAY_MESSAGES, stream_error_event

    event = stream_error_event(GATEWAY_MESSAGES["gateway_restarting"])
    data = json.loads(event.split(b"data: ", 1)[1])
    assert data["error"]["type"] == "overloaded_error"
