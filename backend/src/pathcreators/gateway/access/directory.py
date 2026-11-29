"""Builder and team lookups for the access pipeline, from team membership (E04.S3).

* ``DbBuilderDirectory``: the builder is still a member of the team **and** marked as a
  builder (REG-03). Leaving the team or losing the builder flag ends AI access.
* ``DbTeamDirectory``: the team's status is ``approved`` (E05.S4). Pending, rejected and
  withdrawn teams are refused (rejected and withdrawn each with its own message).

Suspension of a builder or a team (GW-08) is E06.S4: until it adds the flags, ``suspended`` is
always false here. Answers are cached for ``ttl_seconds``; the gateway passes the builder-token
verifier's cache time (10 s), so these checks never extend how long a revocation takes.
E06.S4 adds event-driven invalidation.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.teams.models import Membership, Team
from pathcreators.domain.teams.models import TeamStatus as TeamState
from pathcreators.gateway.access.pipeline import BuilderStatus, TeamStatus

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class _Cache[K, V]:
    def __init__(self, ttl_seconds: float, clock: Callable[[], float]) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._entries: dict[K, tuple[float, V]] = {}

    def get(self, key: K) -> tuple[bool, V | None]:
        hit = self._entries.get(key)
        if hit is not None and self._clock() < hit[0]:
            return True, hit[1]
        return False, None

    def put(self, key: K, value: V) -> V:
        self._entries[key] = (self._clock() + self._ttl, value)
        return value


class DbBuilderDirectory:
    def __init__(
        self,
        session: SessionFactory,
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._cache: _Cache[tuple[uuid.UUID, uuid.UUID], BuilderStatus] = _Cache(ttl_seconds, clock)

    async def builder_status(self, builder_id: uuid.UUID, team_id: uuid.UUID) -> BuilderStatus:
        found, cached = self._cache.get((builder_id, team_id))
        if found and cached is not None:
            return cached
        async with self._session() as db:
            is_builder = (
                await db.execute(
                    select(Membership.is_builder).where(
                        Membership.user_id == builder_id, Membership.team_id == team_id
                    )
                )
            ).scalar_one_or_none()
        return self._cache.put((builder_id, team_id), BuilderStatus(on_team=bool(is_builder)))


class DbTeamDirectory:
    def __init__(
        self,
        session: SessionFactory,
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._cache: _Cache[uuid.UUID, TeamStatus | None] = _Cache(ttl_seconds, clock)

    async def team_status(self, team_id: uuid.UUID) -> TeamStatus | None:
        found, cached = self._cache.get(team_id)
        if found:
            return cached
        async with self._session() as db:
            status = (
                await db.execute(select(Team.status).where(Team.id == team_id))
            ).scalar_one_or_none()
        result = (
            None
            if status is None
            else TeamStatus(
                approved=status == TeamState.APPROVED.value,
                rejected=status == TeamState.REJECTED.value,
                withdrawn=status == TeamState.WITHDRAWN.value,
            )
        )
        return self._cache.put(team_id, result)
