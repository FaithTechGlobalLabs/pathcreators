"""The circuit breaker and failover rules (review findings on E06.S2): no traffic to tripped
upstreams, one half-open probe per cooldown, bounded call amplification, request-specific
errors returned untouched, bad keys tripped, a full local pool not blamed on upstreams."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable
from typing import Any

import httpx2 as httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from pathcreators.domain.upstreams import UpstreamSpec, UpstreamType
from pathcreators.gateway.providers.base import (
    AdapterContext,
    StaticCredentialResolver,
    UpstreamRequest,
)
from pathcreators.gateway.providers.health import MemoryHealthStore, RedisHealthStore
from pathcreators.gateway.providers.pool import NoUpstreamAvailableError, Pool
from tests.gateway.conftest import gateway, msg_body

Handler = Callable[[httpx.Request], httpx.Response]


class Upstreams:
    """N fake upstreams on MockTransports, counting calls, with one shared clock."""

    def __init__(self, n: int, handler: Handler, *, tiers: list[int] | None = None) -> None:
        self.calls: dict[str, int] = {}
        self.now = [1000.0]
        self.health = MemoryHealthStore(clock=lambda: self.now[0])
        self.ids = {f"up-{i}": uuid.uuid4() for i in range(n)}
        self.forgotten: list[uuid.UUID] = []
        upstreams = self

        class Resolver(StaticCredentialResolver):
            def forget(self, credential_id: uuid.UUID) -> None:
                upstreams.forgotten.append(credential_id)

        self.resolver = Resolver({cid: f"sk-fake-{name}" for name, cid in self.ids.items()})
        self.specs = [
            UpstreamSpec(
                name=name,
                type=UpstreamType.ANTHROPIC_API,
                base_url=f"http://{name}.test",
                credential_id=cid,
                tier=(tiers or [1] * n)[i],
            )
            for i, (name, cid) in enumerate(self.ids.items())
        ]

        def counting(request: httpx.Request) -> httpx.Response:
            name = request.url.host.removesuffix(".test")
            self.calls[name] = self.calls.get(name, 0) + 1
            return handler(request)

        self.client = httpx.AsyncClient(
            mounts={f"http://{n}.test": httpx.MockTransport(counting) for n in self.ids}
        )

    def pool(self, **kw: Any) -> Pool:
        ctx = AdapterContext(client=self.client, credentials=self.resolver)
        return Pool(self.specs, ctx, self.health, cooldown_seconds=30, **kw)

    @property
    def total(self) -> int:
        return sum(self.calls.values())


def request(stream: bool = False, path: str = "/v1/messages") -> UpstreamRequest:
    raw = json.dumps(msg_body("hi", stream=stream)).encode()
    return UpstreamRequest(path, raw, json.loads(raw), {})


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"type": "message", "usage": {}})


def failing(status: int, **headers: str) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"type": "error", "error": {}}, headers=headers)

    return handle


async def test_n_failing_upstreams_cost_at_most_the_attempt_budget() -> None:
    up = Upstreams(5, failing(500))
    pool = up.pool(max_attempts=3)
    with pytest.raises(NoUpstreamAvailableError):
        await pool.dispatch(request())
    assert up.total == 3  # not 5, and each at most once
    assert max(up.calls.values()) == 1
    with pytest.raises(NoUpstreamAvailableError):
        await pool.dispatch(request())
    assert up.total == 5  # the two not tried yet
    with pytest.raises(NoUpstreamAvailableError) as caught:
        await pool.dispatch(request())
    assert up.total == 5  # every circuit open: no upstream call at all
    assert caught.value.retry_after == 30


async def test_open_circuits_get_no_traffic_and_half_open_gets_one_probe() -> None:
    up = Upstreams(1, failing(529))
    pool = up.pool()
    with pytest.raises(NoUpstreamAvailableError):
        await pool.dispatch(request())
    up.now[0] += 10  # still cooling down
    with pytest.raises(NoUpstreamAvailableError) as caught:
        await pool.dispatch(request())
    assert up.total == 1
    assert caught.value.retry_after == 20

    up.now[0] += 25  # cooled down: half-open
    results = await asyncio.gather(
        *(pool.dispatch(request()) for _ in range(5)), return_exceptions=True
    )
    assert up.total == 2  # exactly one probe for five concurrent requests
    assert all(isinstance(r, NoUpstreamAvailableError) for r in results)
    state = (await up.health.states(["up-0"]))["up-0"]
    assert state.failures == 2  # the probe failed: open again, for longer (60 s)
    assert state.open_until == up.now[0] + 60


async def test_a_successful_probe_closes_the_circuit() -> None:
    answers = iter([failing(500), ok, ok, ok])
    up = Upstreams(1, lambda r: next(answers)(r))
    pool = up.pool()
    with pytest.raises(NoUpstreamAvailableError):
        await pool.dispatch(request())
    up.now[0] += 31
    result = await pool.dispatch(request())
    await pool.mark_success(result.upstream.name)  # the proxy does this once delivered
    for _ in range(2):
        await pool.dispatch(request())
    assert up.total == 4


async def test_429_retry_after_is_honoured_and_passed_on() -> None:
    up = Upstreams(1, failing(429, **{"retry-after": "120"}))
    pool = up.pool()
    with pytest.raises(NoUpstreamAvailableError) as caught:
        await pool.dispatch(request())
    assert caught.value.retry_after == 120
    state = (await up.health.states(["up-0"]))["up-0"]
    assert state.open_until == up.now[0] + 120  # longer than the 30 s cooldown


async def test_a_count_tokens_429_never_trips_the_shared_circuit() -> None:
    """F-02: count_tokens has its own upstream rate limit. Its 429s must not open the key's
    circuit, which would put every team's model calls on "capacity busy"."""
    rate_limited = failing(429, **{"retry-after": "30"})
    up = Upstreams(1, lambda r: rate_limited(r) if r.url.path.endswith("/count_tokens") else ok(r))
    pool = up.pool()
    for _ in range(5):
        with pytest.raises(NoUpstreamAvailableError) as caught:
            await pool.dispatch(request(path="/v1/messages/count_tokens"))
        assert caught.value.retry_after == 30
    state = (await up.health.states(["up-0"]))["up-0"]
    assert state.failures == 0
    assert not state.is_open(up.now[0])
    result = await pool.dispatch(request())  # model calls still reach the key
    assert result.response.status == 200
    assert up.total == 6
    # A model call's 429 still trips it.
    up2 = Upstreams(1, rate_limited)
    with pytest.raises(NoUpstreamAvailableError):
        await up2.pool().dispatch(request())
    assert (await up2.health.states(["up-0"]))["up-0"].is_open(up2.now[0])


@pytest.mark.parametrize(
    ("status", "error_type"),
    [(403, "permission_error"), (408, "timeout_error"), (409, "conflict"), (400, "invalid")],
)
async def test_request_specific_errors_are_returned_without_tripping(
    status: int, error_type: str
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"type": "error", "error": {"type": error_type}})

    up = Upstreams(2, handle)
    pool = up.pool()
    result = await pool.dispatch(request())
    assert result.response.status == status
    assert json.loads(await result.response.read_all())["error"]["type"] == error_type
    assert up.total == 1  # not failed over: another key would give the same answer
    states = await up.health.states(up.ids)
    assert all(s.closed() for s in states.values())


@pytest.mark.parametrize("status", [401, 403])
async def test_a_rejected_key_trips_only_that_key_and_is_reread(status: int) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "up-0.test":
            body = {"type": "error", "error": {"type": "authentication_error"}}
            return httpx.Response(status, json=body)
        return ok(request)

    up = Upstreams(2, handle, tiers=[1, 2])
    pool = up.pool()
    result = await pool.dispatch(request())
    assert result.upstream.name == "up-1"
    assert up.forgotten == [up.ids["up-0"]]
    states = await up.health.states(up.ids)
    assert not states["up-0"].closed()
    assert states["up-1"].closed()


async def test_a_full_local_pool_is_not_blamed_on_the_upstream() -> None:
    def full(request: httpx.Request) -> httpx.Response:
        raise httpx.PoolTimeout("no connection available")

    up = Upstreams(2, full)
    pool = up.pool()
    with pytest.raises(NoUpstreamAvailableError) as caught:
        await pool.dispatch(request())
    assert caught.value.local
    assert up.total == 1  # the others share the same full pool: don't pile on
    states = await up.health.states(up.ids)
    assert all(s.closed() for s in states.values())


async def test_gateway_answers_capacity_busy_with_the_upstream_retry_after() -> None:
    async def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "45"}, json={"type": "error"})

    mounts = {
        "http://key-a.test": httpx.MockTransport(limited),
        "http://key-b.test": httpx.MockTransport(limited),
    }
    async with gateway(extra_mounts=mounts) as gw:
        r = await gw.post("/v1/messages", msg_body("hi"))
        assert r.status_code == 429
        assert r.headers["retry-after"] == "45"
        assert r.headers["x-should-retry"] == "false"
        assert "Try again in 45 seconds" in r.json()["error"]["message"]


async def test_redispatch_rounds_never_exceed_the_budget() -> None:
    """The proxy re-dispatches when an upstream dies before its first byte; the budget and
    the tried set still bound the calls for the whole request."""
    calls: list[str] = []

    async def dies(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)

        async def body() -> Any:
            raise httpx.ReadError("reset")
            yield b""  # pragma: no cover

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())

    mounts = {
        "http://key-a.test": httpx.MockTransport(dies),
        "http://key-b.test": httpx.MockTransport(dies),
    }
    async with gateway(extra_mounts=mounts) as gw:
        r = await gw.post("/v1/messages", msg_body("hi"))
        assert r.status_code == 429
        assert sorted(calls) == ["key-a.test", "key-b.test"]  # each once


class _HangingRedis:
    """Every call fails like a Redis that times out; counts how often it is touched."""

    def __init__(self) -> None:
        self.touched = 0

    def _fail(self, *args: Any, **kwargs: Any) -> Any:
        self.touched += 1
        raise RedisConnectionError("timed out")

    pipeline = hincrby = incr = set = _fail


async def test_a_hanging_redis_is_skipped_after_the_first_failure() -> None:
    redis = _HangingRedis()
    now = [0.0]
    store = RedisHealthStore(redis, clock=lambda: now[0], redis_retry_seconds=15)  # type: ignore[arg-type]
    await store.states(["a"])
    assert redis.touched == 1
    for _ in range(20):
        await store.states(["a"])
        await store.record_failure("a", "http 500", 30)
        await store.next_index("tier:1")
        await store.try_probe("a", 30)
    assert redis.touched == 1  # fast-fail: local state until the retry time
    assert (await store.states(["a"]))["a"].failures == 20
    now[0] = 16
    await store.next_index("tier:1")
    assert redis.touched == 2  # tries Redis again after redis_retry_seconds
