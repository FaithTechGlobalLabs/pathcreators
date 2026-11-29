"""The live pool: rebuilt from the upstream source when it is older than the refresh interval,
so adding, disabling or removing an upstream applies within a minute without a deploy
(GW-12). Health state lives in the ``HealthStore`` (Redis), so it survives a rebuild.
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
        self._pool: Pool | None = None
        self._loaded_at = 0.0
        self._lock = asyncio.Lock()

    async def pool(self) -> Pool:
        if self._pool is not None and self._clock() - self._loaded_at < self._refresh:
            return self._pool
        async with self._lock:
            if self._pool is not None and self._clock() - self._loaded_at < self._refresh:
                return self._pool
            try:
                specs = await self._source.load()
            except Exception as error:
                if self._pool is None:
                    raise
                # Keep serving with the last good list; try again on the next request.
                log.error("gateway.upstreams_reload_failed", error=type(error).__name__)
                self._loaded_at = self._clock() - self._refresh + 5
                return self._pool
            self._pool = Pool(
                specs,
                self._ctx,
                self._health,
                cooldown_seconds=self._cooldown,
                require_https=self._require_https,
                max_attempts=self._max_attempts,
            )
            self._loaded_at = self._clock()
            log.info(
                "gateway.upstreams_loaded",
                upstreams=[s.name for s in specs if s.enabled],
                disabled=[s.name for s in specs if not s.enabled],
            )
            return self._pool
