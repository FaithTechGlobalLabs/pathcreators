"""Team quotas in a real Redis: the Lua scripts follow the same rules as the in-memory store,
stay atomic under concurrent replicas, and the gateway fails closed when Redis is down in
staging/production (E06.S3.T3, GW-06).

A throwaway ``redis:7-alpine`` (``pc-test-redis-*``, loopback only) unless
``PATHCREATORS_TEST_REDIS_URL`` points at one.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis

from pathcreators.gateway.access.pipeline import AccessContext, AccessDenied, Caller, TokenClaims
from pathcreators.gateway.quota.service import QuotaStep, StaticQuotaSource
from pathcreators.gateway.quota.settings import QuotaSettings
from pathcreators.gateway.quota.store import (
    Limits,
    QuotaStore,
    RedisQuotaStore,
    Usage,
    Verdict,
)
from tests.gateway.quota_scenarios import SCENARIOS, Clock
from tests.gateway.quota_support import quota_state


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    external = os.environ.get("PATHCREATORS_TEST_REDIS_URL")
    if external:
        yield external
        return
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.community.redis import RedisContainer

    container = RedisContainer("redis:7-alpine")
    container.with_name(f"pc-test-redis-{uuid.uuid4().hex[:8]}")
    container.with_kwargs(labels={"com.pathcreators.purpose": "pytest"})
    container.ports["6379"] = ("127.0.0.1", None)  # type: ignore[assignment]
    with container:
        port = container.get_exposed_port(6379)
        yield f"redis://127.0.0.1:{port}/0"


@pytest.fixture
async def redis(redis_url: str) -> AsyncIterator[Redis]:
    client = Redis.from_url(redis_url)
    yield client
    await client.aclose()


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_redis_store(
    redis: Redis, scenario: Callable[[Callable[[Clock], QuotaStore]], Awaitable[None]]
) -> None:
    prefix = f"pc:test:{uuid.uuid4().hex[:6]}:"
    await scenario(lambda clock: RedisQuotaStore(redis, prefix=prefix, clock=clock))


async def test_admission_is_atomic_across_replicas(redis_url: str) -> None:
    """Six replicas (their own connections) race 300 requests for one team: never more in
    flight than allowed, and exactly as many admitted as the bucket holds."""
    prefix = f"pc:test:{uuid.uuid4().hex[:6]}:"
    clients = [Redis.from_url(redis_url) for _ in range(6)]
    clock = Clock()
    replicas = [RedisQuotaStore(c, prefix=prefix, clock=clock) for c in clients]
    team = uuid.uuid4()
    await replicas[0].initialize(team, Usage())
    limits = Limits(
        budget_micros=10**9,
        token_limit=10**9,
        request_limit=10**6,
        rate_per_minute=1,  # no refill to speak of during the test
        burst=40,
        max_concurrent=1000,
    )
    try:
        results = await asyncio.gather(*(replicas[i % 6].admit(team, limits) for i in range(300)))
        admitted = [r for r in results if r.ok]
        assert len(admitted) == 40
        assert {r.verdict for r in results if not r.ok} == {Verdict.RATE}
        live = await replicas[1].usage(team)
        assert live is not None
        assert live.in_flight == 40
        assert live.used_requests == 40

        # And the concurrency cap holds under a race too.
        team2 = uuid.uuid4()
        await replicas[0].initialize(team2, Usage())
        capped = Limits(**{**limits.__dict__, "burst": 1000, "max_concurrent": 7})
        results = await asyncio.gather(*(replicas[i % 6].admit(team2, capped) for i in range(120)))
        assert sum(r.ok for r in results) == 7
    finally:
        for c in clients:
            await c.aclose()


async def test_lost_redis_data_is_reseeded_from_the_database_totals(redis: Redis) -> None:
    """Redis restarted empty: the step seeds the counters from ``team_quotas`` (the source's
    ``used``) instead of handing the team a fresh budget."""
    prefix = f"pc:test:{uuid.uuid4().hex[:6]}:"
    store = RedisQuotaStore(redis, prefix=prefix)
    team, event = uuid.uuid4(), uuid.uuid4()
    state = quota_state(team, event, budget_usd=0.01)
    spent = Usage(used_micros=10_000, used_tokens=5, used_requests=3)  # all of it
    source = StaticQuotaSource({team: state.__class__(**{**state.__dict__, "used": spent})})
    step = QuotaStep(source, store, fail_open=False, settings=QuotaSettings())
    with pytest.raises(AccessDenied) as refused:
        await step.check(_ctx(team, event))
    assert refused.value.code == "quota_exhausted"
    assert (await store.usage(team)) == Usage(10_000, 5, 3, 0, 0)


def _ctx(team: uuid.UUID, event: uuid.UUID) -> AccessContext:
    ctx = AccessContext(caller=Caller(token="t", now=datetime.now(UTC)))
    ctx.claims = TokenClaims(uuid.uuid4(), uuid.uuid4(), team, event)
    return ctx


async def test_redis_down_fails_closed_in_staging_and_open_locally() -> None:
    """Same policy as the sign-in rate limiter: deployed gateways refuse (429, retry in 30 s)
    when they can't check the budget; local ones let the request through and log it."""
    broken = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    store = RedisQuotaStore(broken)
    team, event = uuid.uuid4(), uuid.uuid4()
    source = StaticQuotaSource({team: quota_state(team, event)})
    closed = QuotaStep(source, store, fail_open=False)
    with pytest.raises(AccessDenied) as refused:
        await closed.check(_ctx(team, event))
    assert refused.value.code == "quota_unavailable"
    assert refused.value.retry_after == 30
    assert refused.value.retry is False
    ctx = _ctx(team, event)
    await QuotaStep(source, store, fail_open=True).check(ctx)  # does not raise
    assert "quota_lease" not in ctx.notes
    await broken.aclose()


async def test_production_uses_redis_time(redis: Redis) -> None:
    """Without a test clock the scripts read Redis's own ``TIME``, so replicas whose clocks
    disagree still share one bucket."""
    store = RedisQuotaStore(redis, prefix=f"pc:test:{uuid.uuid4().hex[:6]}:")
    team = uuid.uuid4()
    await store.initialize(team, Usage())
    limits = Limits(10**6, 10**6, 10**6, rate_per_minute=1, burst=1, max_concurrent=10)
    first = await store.admit(team, limits)
    assert first.ok
    assert first.lease is not None
    assert (await store.admit(team, limits)).verdict is Verdict.RATE
    assert await store.renew(team, first.lease, 120)
