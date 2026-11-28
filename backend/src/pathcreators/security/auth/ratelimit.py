"""Fixed-window rate limits: Redis in the stack, in memory for tests and a bare local run."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger(__name__)

KEY_PREFIX = "pc:auth:rl:"


class RateLimitUnavailableError(RuntimeError):
    """The counter store is down and this environment fails closed (staging/production)."""


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Count one attempt for ``key``. True if it is within ``limit`` for the window."""
        ...

    async def close(self) -> None: ...


class InMemoryRateLimiter:
    """Per-process counters. Correct for one process only, so never used outside local/test."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        now = self._clock()
        started, count = self._windows.get(key, (now, 0))
        if now - started >= window_seconds:
            started, count = now, 0
        count += 1
        self._windows[key] = (started, count)
        return count <= limit

    async def close(self) -> None:
        self._windows.clear()


class RedisRateLimiter:
    """``INCR`` plus ``EXPIRE … NX`` in one round trip. Shared by every API replica.

    If Redis is unreachable:

    * staging and production **fail closed**: ``hit`` raises ``RateLimitUnavailableError``
      and sign-in answers 503 "try again in a minute" until Redis is back;
    * local and test **fail open** (``fail_open=True``), so a stopped Redis doesn't block
      development.
    """

    def __init__(self, client: Redis, *, fail_open: bool = False) -> None:
        self._redis = client
        self._fail_open = fail_open

    @classmethod
    def from_url(cls, url: str, *, fail_open: bool = False) -> RedisRateLimiter:
        client = Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
        return cls(client, fail_open=fail_open)

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        full_key = KEY_PREFIX + key
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(full_key)
                pipe.expire(full_key, window_seconds, nx=True)
                count, _ = await pipe.execute()
        except (RedisError, OSError) as exc:
            log.error(
                "auth.rate_limit_unavailable",
                error=type(exc).__name__,
                fail_open=self._fail_open,
            )
            if self._fail_open:
                return True
            raise RateLimitUnavailableError("rate-limit store unavailable") from None
        return int(count) <= limit

    async def close(self) -> None:
        await self._redis.aclose()
