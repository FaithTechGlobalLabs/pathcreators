"""The live pool: rebuilt from the upstream source when the routing version moves (about a
second after an admin's change) or when it is older than the refresh interval, so adding,
disabling or removing an upstream applies without a deploy (GW-12, ``routing.py``). Health
state lives in the ``HealthStore`` (Redis), so it survives a rebuild.

A rebuild also drops the opened credentials the resolver keeps (``forget_all``): a rotated
credential bumps the routing version too, so its new value is used from the next request on
(E12.S4).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

import structlog

from pathcreators.domain.upstreams.service import UpstreamSource
from pathcreators.gateway.providers.base import AdapterContext
from pathcreators.gateway.providers.health import HealthStore
from pathcreators.gateway.providers.pool import Pool
from pathcreators.gateway.providers.routing import RoutingVersion, VersionWatch

log = structlog.get_logger(__name__)


class LivePool:
    def __init__(
        self,
        source: UpstreamSource,
        ctx: AdapterContext,
        health: HealthStore,
        *,
        refresh_seconds: float = 30.0,
        cooldown_seconds: float = 30.0,
        require_https: bool = False,
        max_attempts: int = 3,
        version: RoutingVersion | None = None,
        check_seconds: float = 1.0,
        anthropic_hosts: frozenset[str] = frozenset({"api.anthropic.com"}),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._source = source
        self._ctx = ctx
        self._health = health
        self._refresh = refresh_seconds
        self._cooldown = cooldown_seconds
        self._require_https = require_https
        self._max_attempts = max_attempts
        self._clock = clock
        self._anthropic_hosts = anthropic_hosts
        self._pool: Pool | None = None
        self._watch = VersionWatch(
            version, refresh_seconds=refresh_seconds, check_seconds=check_seconds, clock=clock
        )
        self._lock = asyncio.Lock()

    @property
    def current(self) -> Pool | None:
        """The pool as last loaded (for the health prober), without reloading."""
        return self._pool

    async def pool(self) -> Pool:
        if self._pool is not None and not await self._watch.stale():
            return self._pool
        seen = self._watch.loaded_at
        async with self._lock:
            if self._pool is not None and self._watch.loaded_at != seen:
                return self._pool  # another request reloaded it while we waited
            moved = await self._watch.loaded()
            forget_all = getattr(self._ctx.credentials, "forget_all", None)
            if forget_all is not None and moved:
                # Only when the version moved (a rotation bumps it): a periodic reload keeps
                # the cache, so a database blink right after it can't strand every key (R-24).
                forget_all()
            try:
                specs = await self._source.load()
            except Exception as error:
                if self._pool is None:
                    raise
                # Keep serving with the last good list; try again on the next request.
                log.error("gateway.upstreams_reload_failed", error=type(error).__name__)
                self._watch.retry_soon()
                return self._pool
            self._pool = Pool(
                specs,
                self._ctx,
                self._health,
                cooldown_seconds=self._cooldown,
                require_https=self._require_https,
                max_attempts=self._max_attempts,
                anthropic_hosts=self._anthropic_hosts,
            )
            log.info(
                "gateway.upstreams_loaded",
                upstreams=[s.name for s in specs if s.enabled],
                disabled=[s.name for s in specs if not s.enabled],
            )
            return self._pool
