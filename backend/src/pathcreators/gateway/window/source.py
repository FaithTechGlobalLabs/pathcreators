"""Event AI windows from the ``events`` table (``window_opens_at`` / ``window_closes_at``).

Cached in memory for ``ttl_seconds`` (10 s by default, the builder-token cache time), so a
changed window applies within seconds (GW-07 "event closed" needs no device action).
E06.S4 adds event-driven invalidation over Redis for close-early and extend.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.gateway.access.pipeline import EventWindow


class DbEventWindows:
    def __init__(
        self,
        session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[uuid.UUID, tuple[float, EventWindow | None]] = {}

    async def window(self, event_id: uuid.UUID) -> EventWindow | None:
        hit = self._cache.get(event_id)
        if hit is not None and self._clock() < hit[0]:
            return hit[1]
        async with self._session() as db:
            row = (
                await db.execute(
                    select(Event.name, Event.window_opens_at, Event.window_closes_at).where(
                        Event.id == event_id
                    )
                )
            ).one_or_none()
        window = None if row is None else EventWindow(row[0], row[1], row[2])
        self._cache[event_id] = (self._clock() + self._ttl, window)
        return window
