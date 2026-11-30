"""Per-request routing data, cached with invalidation (GW-12, GW-13).

The gateway evaluates the event's routing policy on **every** request, from memory. Two
things keep that memory fresh:

* **a version counter** in Redis (``pc:gw:routing:version``), read together with the
  credential store's own counter (``pc:credentials:version``, bumped on a rotation). Every
  change to upstreams, policies or capability results bumps the first (the admin API, the
  upstream and captest commands). Each replica reads them at most every
  ``gateway_routing_check_seconds`` (1 s) and reloads when either moved, so a change, such
  as disabling the primary upstream, applies within about a second;
* **a time limit** (``gateway_upstream_refresh_seconds``, 30 s): reload anyway, so changes
  apply within a minute even without Redis (GW-13: "within 1 min").

A failed load keeps the last good data and retries a few seconds later; requests are never
failed because the database blinked.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from typing import Protocol

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.providers.policy import Clearance, RoutingPolicy
from pathcreators.security.credentials.notify import CREDENTIALS_VERSION_KEY as CREDENTIALS_KEY

log = structlog.get_logger(__name__)

VERSION_KEY = "pc:gw:routing:version"
RETRY_AFTER_FAILURE_SECONDS = 5.0


class RoutingVersion(Protocol):
    async def current(self) -> str | None: ...

    async def bump(self) -> None: ...


class RedisRoutingVersion:
    """The routing version, combined with the credential store's version
    (``security/credentials/notify.py``): a rotated key reloads the pool like a routing
    change, without the store knowing about gateways."""

    def __init__(
        self, redis: Redis, key: str = VERSION_KEY, also: tuple[str, ...] = (CREDENTIALS_KEY,)
    ) -> None:
        self._redis = redis
        self._key = key
        self._keys = [key, *also]

    async def current(self) -> str | None:
        try:
            values = await self._redis.mget(self._keys)
        except (RedisError, OSError):
            return None  # unknown: the time limit still applies
        return ":".join(
            "0" if v is None else (v.decode() if isinstance(v, bytes) else str(v)) for v in values
        )

    async def bump(self) -> None:
        try:
            await self._redis.incr(self._key)
        except (RedisError, OSError) as error:
            log.warning("routing.version_bump_failed", error=type(error).__name__)


class MemoryRoutingVersion:
    """One process (tests)."""

    def __init__(self) -> None:
        self.value = 0

    async def current(self) -> str | None:
        return str(self.value)

    async def bump(self) -> None:
        self.value += 1


async def bump_routing_version(redis_url: str | None) -> None:
    """Tell every gateway replica to reload routing data now (best effort; without Redis the
    gateways pick the change up within their refresh interval)."""
    if not redis_url:
        return
    client = Redis.from_url(redis_url, socket_timeout=1, socket_connect_timeout=1)
    try:
        await RedisRoutingVersion(client).bump()
    finally:
        await client.aclose()


class VersionWatch:
    """Says when cached data must be reloaded: the version moved, or it is too old."""

    def __init__(
        self,
        version: RoutingVersion | None,
        *,
        refresh_seconds: float,
        check_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._version = version
        self._refresh = refresh_seconds
        self._check = check_seconds
        self._clock = clock
        self._seen: str | None = None
        self._checked_at = -float("inf")
        self.loaded_at = -float("inf")

    async def stale(self) -> bool:
        now = self._clock()
        if now - self.loaded_at >= self._refresh:
            return True
        if self._version is None or now - self._checked_at < self._check:
            return False
        self._checked_at = now
        current = await self._version.current()
        return current is not None and self._seen is not None and current != self._seen

    async def loaded(self) -> bool:
        """Call right before reading the data: a change made during the load is not lost.
        True when the version moved since the last load (or can't be told: no version)."""
        self.loaded_at = self._clock()
        self._checked_at = self.loaded_at
        if self._version is None:
            return True
        before = self._seen
        self._seen = await self._version.current()
        return before is None or self._seen is None or self._seen != before

    def retry_soon(self) -> None:
        self.loaded_at = self._clock() - self._refresh + RETRY_AFTER_FAILURE_SECONDS


class DbPolicySource:
    """Routing policies from ``routing_policies`` (+ capability results), per event."""

    def __init__(
        self,
        session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        defaults: RoutingPolicy,
        *,
        accept_mock_tests: bool,
        version: RoutingVersion | None = None,
        refresh_seconds: float = 30.0,
        check_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._defaults = defaults
        self._accept_mock = accept_mock_tests
        self._watch = VersionWatch(
            version, refresh_seconds=refresh_seconds, check_seconds=check_seconds, clock=clock
        )
        self._cache: dict[uuid.UUID | None, RoutingPolicy] = {}
        self._cleared: Mapping[str, Clearance] | None = None
        """Capability clearances: the same for every event, loaded once per reload."""
        self._lock = asyncio.Lock()

    async def policy_for(self, event_id: uuid.UUID | None) -> RoutingPolicy:
        if await self._watch.stale():
            self._cache.clear()
            self._cleared = None
        hit = self._cache.get(event_id)
        if hit is not None:
            return hit
        async with self._lock:
            hit = self._cache.get(event_id)
            if hit is not None:
                return hit
            from pathcreators.domain.upstreams.routing import cleared_providers, load_policy

            fresh = not self._cache
            if fresh:
                await self._watch.loaded()
            try:
                async with self._session() as db:
                    if self._cleared is None:
                        self._cleared = await cleared_providers(db, accept_mock=self._accept_mock)
                    policy = await load_policy(
                        db,
                        event_id,
                        self._defaults,
                        accept_mock=self._accept_mock,
                        cleared=self._cleared,
                    )
            except Exception as error:
                log.error("routing.policy_load_failed", error=type(error).__name__)
                self._watch.retry_soon()
                return self._defaults  # Claude through the default tiers; never other providers
            self._cache[event_id] = policy
            return policy
