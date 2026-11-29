"""Event AI windows from the ``events`` table (``window_opens_at`` / ``window_closes_at``).

Cached in memory for ``ttl_seconds`` (10 s by default, the builder-token cache time). Close
early and extend (EVT-03, ``domain/events/window.py``) publish an invalidation over Redis, and
``forget_access`` drops the event's entry on every replica at once (``gateway/access/
invalidation.py``); the lifetime is the fallback. GW-07 "event closed" needs no device action.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.gateway.access.cache import VersionedCache
from pathcreators.gateway.access.invalidation import Invalidation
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
        self._cache: VersionedCache[uuid.UUID, EventWindow | None] = VersionedCache(
            ttl_seconds, clock
        )

    async def window(self, event_id: uuid.UUID) -> EventWindow | None:
        found, cached = self._cache.get(event_id)
        if found:
            return cached
        ticket = self._cache.ticket()
        async with self._session() as db:
            row = (
                await db.execute(
                    select(
                        Event.name, Event.window_opens_at, Event.window_closes_at, Event.timezone
                    ).where(Event.id == event_id)
                )
            ).one_or_none()
        window = None if row is None else EventWindow(row[0], row[1], row[2], row[3])
        return self._cache.put(event_id, window, ticket)

    def forget_access(self, change: Invalidation) -> None:
        if change.scope == "all":
            self._cache.drop()
        elif change.scope == "event" and change.event_id is not None:
            self._cache.drop(keep=lambda key: key != change.event_id)
