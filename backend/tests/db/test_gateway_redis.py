"""Upstream health shared between gateway replicas through a real Redis (ADR-008, NFR-05).

A throwaway ``redis:7-alpine`` (``pc-test-redis-*``, loopback only) unless
``PATHCREATORS_TEST_REDIS_URL`` points at one.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from redis.asyncio import Redis

from pathcreators.gateway.providers.health import RedisHealthStore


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


async def test_two_replicas_share_upstream_health(redis: Redis) -> None:
    prefix = f"pc:test:{uuid.uuid4().hex[:6]}:"
    now = [1000.0]
    replica_a = RedisHealthStore(redis, prefix=prefix, clock=lambda: now[0])
    replica_b = RedisHealthStore(redis, prefix=prefix, clock=lambda: now[0])

    await replica_a.record_failure("key-a", "http 529", 30)
    seen_by_b = await replica_b.states(["key-a", "key-b"])
    assert not seen_by_b["key-a"].healthy(now[0])
    assert seen_by_b["key-a"].last_error == "http 529"
    assert seen_by_b["key-b"].healthy(now[0])

    await replica_b.record_failure("key-a", "http 529", 30)
    assert (await replica_a.states(["key-a"]))["key-a"].open_until == 1060  # backoff doubled

    await replica_b.record_success("key-a")
    state = (await replica_a.states(["key-a"]))["key-a"]
    assert state.failures == 0
    assert state.healthy(now[0])
    assert state.served == 1

    # round-robin counters are shared too: the replicas take turns, not both "first"
    picks = [await r.next_index("tier:1") for r in (replica_a, replica_b, replica_a, replica_b)]
    assert picks == [0, 1, 2, 3]


async def test_a_redis_outage_degrades_to_local_state() -> None:
    broken = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    store = RedisHealthStore(broken)
    await store.record_failure("key-a", "http 500", 30)  # does not raise
    states = await store.states(["key-a"])
    assert states["key-a"].failures == 1  # from the in-memory copy
    assert await store.next_index("tier:1") == 0
    await broken.aclose()


async def test_one_half_open_probe_across_replicas(redis: Redis) -> None:
    prefix = f"pc:test:{uuid.uuid4().hex[:6]}:"
    replicas = [RedisHealthStore(redis, prefix=prefix) for _ in range(4)]
    await replicas[0].record_failure("key-a", "http 529", 30)
    got = [await r.try_probe("key-a", 30) for r in replicas]
    assert got == [True, False, False, False]  # a lease, not a per-process flag
    await replicas[2].record_success("key-a")  # the probe succeeded: circuit closed
    assert (await replicas[3].states(["key-a"]))["key-a"].closed()
    await replicas[1].record_failure("key-a", "http 529", 30)
    assert await replicas[3].try_probe("key-a", 30)  # a new failure clears the old lease
