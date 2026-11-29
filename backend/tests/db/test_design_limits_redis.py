"""Design quotas and the workspace-wide Mobbin limit in a real Redis (E10.S1.T3, T4): the Lua
script follows the same rules as the in-memory limiter, stays atomic when replicas race, and
fails closed in staging and production when Redis is down.

A throwaway ``redis:7-alpine`` (``pc-test-redis-*``, loopback only) unless
``PATHCREATORS_TEST_REDIS_URL`` points at one. The rolling window is shortened to 1 s so time
can pass for real.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
from redis.asyncio import Redis

from pathcreators.design_gateway.limits import (
    DesignLimiterUnavailableError,
    DesignLimits,
    DesignVerdict,
    RedisDesignLimiter,
)
from tests.db.test_quota_redis import redis_url
from tests.design_gateway.limit_scenarios import SCENARIOS, Scenario

__all__ = ["redis_url"]


@pytest.fixture
async def redis(redis_url: str) -> AsyncIterator[Redis]:
    client = Redis.from_url(redis_url)
    yield client
    await client.aclose()


def limiter_on(redis: Redis, window_seconds: int = 1) -> RedisDesignLimiter:
    # A prefix per test: the workspace window is shared by design, so tests mustn't share it.
    return RedisDesignLimiter(
        redis, prefix=f"pc:test:design:{{{uuid.uuid4().hex}}}:", window_seconds=window_seconds
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_redis_limiter(redis: Redis, scenario: Scenario) -> None:
    async def advance(seconds: float) -> None:
        await asyncio.sleep(seconds)

    await scenario(limiter_on(redis), advance)


async def test_racing_replicas_never_pass_the_workspace_limit(redis_url: str) -> None:
    """Six replicas (each its own connection pool), forty teams, all at once: exactly the
    workspace limit gets through."""
    clients = [Redis.from_url(redis_url, max_connections=200) for _ in range(6)]
    prefix = f"pc:test:design:{{{uuid.uuid4().hex}}}:"
    replicas = [RedisDesignLimiter(c, prefix=prefix) for c in clients]
    limits = DesignLimits(quota=100, team_per_minute=100, org_per_minute=60)
    teams = [uuid.uuid4() for _ in range(40)]
    for team in teams:
        await replicas[0].initialize(team, 0)
    results = await asyncio.gather(
        *(replicas[i % 6].admit(teams[i % 40], limits) for i in range(200))
    )
    verdicts = [r.verdict for r in results]
    assert verdicts.count(DesignVerdict.OK) == 60
    assert verdicts.count(DesignVerdict.ORG_RATE) == 140
    used = [await replicas[0].used(t) or 0 for t in teams]
    assert sum(used) == 60
    for client in clients:
        await client.aclose()


async def test_redis_down_is_reported() -> None:
    broken = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2, socket_timeout=0.2)
    limiter = RedisDesignLimiter(broken)
    limits = DesignLimits(quota=1, team_per_minute=1, org_per_minute=1)
    with pytest.raises(DesignLimiterUnavailableError):
        await limiter.admit(uuid.uuid4(), limits)
    with pytest.raises(DesignLimiterUnavailableError):
        await limiter.used(uuid.uuid4())
    await broken.aclose()
