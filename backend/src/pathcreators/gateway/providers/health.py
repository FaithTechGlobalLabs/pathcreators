"""Upstream health and round-robin state (GW-14, ADR-008).

A circuit breaker per upstream, with three states:

* **closed** (no recent failure): gets traffic;
* **open** (failed, cooling down): gets **no** traffic. Each failure opens it for
  ``cooldown x 2^(failures-1)`` seconds (capped at 8x), or longer if the upstream said so in
  ``retry-after``;
* **half-open** (cooled down, not yet proven): exactly **one** request per cooldown may
  probe it, by taking a lease (``try_probe``; ``SET NX EX`` in Redis, so one probe across all
  replicas). A fully delivered response closes the circuit; a failure re-opens it, longer.

``RedisHealthStore`` shares this between gateway replicas (implementation plan §3). If Redis
fails or hangs, it trips a local breaker: for ``redis_retry_seconds`` it doesn't touch Redis
at all and runs on its in-memory copy, so a Redis outage costs one short timeout, not one per
request. Reasons are short and fixed (``http 529``, ``transport: ConnectError``): never content.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger(__name__)

MAX_BACKOFF_FACTOR = 8
STATE_TTL_SECONDS = 24 * 3600
REASON_MAX_LENGTH = 120


@dataclass(frozen=True)
class HealthState:
    failures: int = 0
    open_until: float = 0.0
    last_error: str = ""
    served: int = 0

    def closed(self) -> bool:
        return self.failures == 0

    def is_open(self, now: float) -> bool:
        return self.failures > 0 and now < self.open_until

    def half_open(self, now: float) -> bool:
        return self.failures > 0 and now >= self.open_until

    def healthy(self, now: float) -> bool:
        """Takes ordinary traffic (closed). For status pages and tests."""
        return self.closed()

    def seconds_left(self, now: float) -> int:
        return max(1, math.ceil(self.open_until - now))


def status_label(state: HealthState | None, now: float) -> str | None:
    """How an upstream's health reads on the admin screens: ``closed`` (healthy), ``open``
    (cooling down) or ``half-open``; ``None`` before it has served or failed anything, so a
    brand-new upstream reads "Not checked yet", never "Healthy" (#41)."""
    if state is None or (state.served == 0 and state.failures == 0):
        return None
    if state.closed():
        return "closed"
    return "open" if state.is_open(now) else "half-open"


def cooldown_for(failures: int, cooldown_seconds: float) -> float:
    factor: int = min(2 ** max(failures - 1, 0), MAX_BACKOFF_FACTOR)
    return cooldown_seconds * factor


class HealthStore(Protocol):
    async def states(self, names: Iterable[str]) -> dict[str, HealthState]: ...

    async def record_failure(
        self, name: str, reason: str, cooldown_seconds: float, *, at_least: float = 0.0
    ) -> None: ...

    async def record_success(self, name: str) -> None: ...

    async def try_probe(self, name: str, ttl_seconds: float) -> bool:
        """Take the one half-open probe for ``name`` for ``ttl_seconds``. True if we got it."""
        ...

    async def next_index(self, key: str) -> int:
        """A counter for round-robin inside a tier."""
        ...

    def now(self) -> float: ...


class MemoryHealthStore:
    """One process's view (tests, a single local gateway)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._states: dict[str, HealthState] = {}
        self._counters: dict[str, int] = {}
        self._probes: dict[str, float] = {}

    def now(self) -> float:
        return self._clock()

    async def states(self, names: Iterable[str]) -> dict[str, HealthState]:
        return {n: self._states.get(n, HealthState()) for n in names}

    async def record_failure(
        self, name: str, reason: str, cooldown_seconds: float, *, at_least: float = 0.0
    ) -> None:
        old = self._states.get(name, HealthState())
        failures = old.failures + 1
        wait = max(cooldown_for(failures, cooldown_seconds), at_least)
        self._states[name] = HealthState(
            failures=failures,
            open_until=self.now() + wait,
            last_error=reason[:REASON_MAX_LENGTH],
            served=old.served,
        )
        self._probes.pop(name, None)

    async def record_success(self, name: str) -> None:
        old = self._states.get(name, HealthState())
        self._states[name] = HealthState(served=old.served + 1)
        self._probes.pop(name, None)

    async def try_probe(self, name: str, ttl_seconds: float) -> bool:
        now = self.now()
        if self._probes.get(name, 0.0) > now:
            return False
        self._probes[name] = now + ttl_seconds
        return True

    async def next_index(self, key: str) -> int:
        value = self._counters.get(key, 0)
        self._counters[key] = value + 1
        return value


class RedisHealthStore:
    """Health shared by every gateway replica, with an in-memory fallback."""

    def __init__(
        self,
        redis: Redis,
        *,
        prefix: str = "pc:gw:",
        clock: Callable[[], float] = time.time,
        redis_retry_seconds: float = 15.0,
    ) -> None:
        self._redis = redis
        self._prefix = prefix
        self._clock = clock
        self._fallback = MemoryHealthStore(clock)
        self._retry = redis_retry_seconds
        self._down_until = 0.0

    def now(self) -> float:
        return self._clock()

    def _key(self, name: str) -> str:
        return f"{self._prefix}upstream:{name}"

    def _usable(self) -> bool:
        return self.now() >= self._down_until

    def _degraded(self, error: BaseException) -> None:
        if self._usable():
            log.warning("gateway.health_store_degraded", error=type(error).__name__)
        self._down_until = self.now() + self._retry

    async def states(self, names: Iterable[str]) -> dict[str, HealthState]:
        names = list(names)
        if not self._usable():
            return await self._fallback.states(names)
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for name in names:
                    pipe.hgetall(self._key(name))
                rows = await pipe.execute()
        except (RedisError, OSError) as error:
            self._degraded(error)
            return await self._fallback.states(names)
        out: dict[str, HealthState] = {}
        for name, row in zip(names, rows, strict=True):
            fields = {
                (k.decode() if isinstance(k, bytes) else k): (
                    v.decode() if isinstance(v, bytes) else v
                )
                for k, v in (row or {}).items()
            }
            out[name] = HealthState(
                failures=int(fields.get("failures", 0)),
                open_until=float(fields.get("open_until", 0.0)),
                last_error=str(fields.get("last_error", "")),
                served=int(fields.get("served", 0)),
            )
        return out

    async def record_failure(
        self, name: str, reason: str, cooldown_seconds: float, *, at_least: float = 0.0
    ) -> None:
        await self._fallback.record_failure(name, reason, cooldown_seconds, at_least=at_least)
        if not self._usable():
            return
        key = self._key(name)
        try:
            failures = int(await self._redis.hincrby(key, "failures", 1))
            wait = max(cooldown_for(failures, cooldown_seconds), at_least)
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.hset(
                    key,
                    mapping={
                        "open_until": self.now() + wait,
                        "last_error": reason[:REASON_MAX_LENGTH],
                    },
                )
                pipe.expire(key, STATE_TTL_SECONDS)
                pipe.delete(f"{key}:probe")
                await pipe.execute()
        except (RedisError, OSError) as error:
            self._degraded(error)

    async def record_success(self, name: str) -> None:
        await self._fallback.record_success(name)
        if not self._usable():
            return
        key = self._key(name)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.hset(key, mapping={"failures": 0, "open_until": 0, "last_error": ""})
                pipe.hincrby(key, "served", 1)
                pipe.expire(key, STATE_TTL_SECONDS)
                pipe.delete(f"{key}:probe")
                await pipe.execute()
        except (RedisError, OSError) as error:
            self._degraded(error)

    async def try_probe(self, name: str, ttl_seconds: float) -> bool:
        if not self._usable():
            return await self._fallback.try_probe(name, ttl_seconds)
        try:
            got = await self._redis.set(
                f"{self._key(name)}:probe", "1", nx=True, px=max(1, int(ttl_seconds * 1000))
            )
        except (RedisError, OSError) as error:
            self._degraded(error)
            return await self._fallback.try_probe(name, ttl_seconds)
        return bool(got)

    async def next_index(self, key: str) -> int:
        if not self._usable():
            return await self._fallback.next_index(key)
        try:
            return int(await self._redis.incr(f"{self._prefix}rr:{key}")) - 1
        except (RedisError, OSError) as error:
            self._degraded(error)
            return await self._fallback.next_index(key)
