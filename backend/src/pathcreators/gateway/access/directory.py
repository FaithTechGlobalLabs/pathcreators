"""Builder and team lookups for the access pipeline, from team membership (E04.S3).

* ``DbBuilderDirectory``: the builder is still a member of the team **and** marked as a
  builder (REG-03). Leaving the team or losing the builder flag ends AI access.
* ``DbTeamDirectory``: the team's status is ``approved`` (E05.S4). Pending, rejected and
  withdrawn teams are refused (rejected and withdrawn each with its own message).

A builder (for the whole event, on any team) or a whole team suspended by an event manager
(GW-08, E06.S4) is ``suspended``: a row in ``access_suspensions`` (``models.py``). Answers are
cached for ``ttl_seconds``; the gateway passes the builder-token verifier's cache time (10 s),
so these checks never extend how long a revocation takes. ``forget_access`` drops entries when
the Redis invalidation listener says access changed (``invalidation.py``), so a suspension or
restore applies at once.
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
from pathcreators.gateway.access.cache import VersionedCache
from pathcreators.gateway.access.invalidation import Invalidation
from pathcreators.gateway.access.models import AccessSuspension
from pathcreators.gateway.access.pipeline import BuilderStatus, TeamStatus

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class DbBuilderDirectory:
    def __init__(
        self,
        session: SessionFactory,
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._cache: VersionedCache[tuple[uuid.UUID, uuid.UUID], BuilderStatus] = VersionedCache(
            ttl_seconds, clock
        )

    async def builder_status(self, builder_id: uuid.UUID, team_id: uuid.UUID) -> BuilderStatus:
        found, cached = self._cache.get((builder_id, team_id))
        if found and cached is not None:
            return cached
        ticket = self._cache.ticket()
        async with self._session() as db:
            row = (
                await db.execute(
                    select(Membership.is_builder, AccessSuspension.id)
                    .outerjoin(
                        AccessSuspension,
                        (AccessSuspension.event_id == Membership.event_id)
                        & (AccessSuspension.user_id == Membership.user_id),
                    )
                    .where(Membership.user_id == builder_id, Membership.team_id == team_id)
                )
            ).one_or_none()
        status = (
            BuilderStatus(on_team=False)
            if row is None
            else BuilderStatus(on_team=bool(row[0]), suspended=row[1] is not None)
        )
        return self._cache.put((builder_id, team_id), status, ticket)

    def forget_access(self, change: Invalidation) -> None:
        if change.scope == "all":
            self._cache.drop()
        elif change.scope == "team":
            self._cache.drop(keep=lambda key: key[1] != change.team_id)
        elif change.scope == "builder":  # suspensions are per person per event: every team
            self._cache.drop(keep=lambda key: key[0] != change.user_id)


class DbTeamDirectory:
    def __init__(
        self,
        session: SessionFactory,
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._cache: VersionedCache[uuid.UUID, TeamStatus | None] = VersionedCache(
            ttl_seconds, clock
        )

    async def team_status(self, team_id: uuid.UUID) -> TeamStatus | None:
        found, cached = self._cache.get(team_id)
        if found:
            return cached
        ticket = self._cache.ticket()
        suspended = (
            select(AccessSuspension.id)
            .where(AccessSuspension.team_id == Team.id, AccessSuspension.user_id.is_(None))
            .exists()
        )
        async with self._session() as db:
            row = (
                await db.execute(select(Team.status, suspended).where(Team.id == team_id))
            ).one_or_none()
        result = (
            None
            if row is None
            else TeamStatus(
                approved=row[0] == TeamState.APPROVED.value,
                rejected=row[0] == TeamState.REJECTED.value,
                withdrawn=row[0] == TeamState.WITHDRAWN.value,
                suspended=bool(row[1]),
            )
        )
        return self._cache.put(team_id, result, ticket)

    def forget_access(self, change: Invalidation) -> None:
        if change.scope == "all":
            self._cache.drop()
        elif change.scope in ("team", "builder"):
            self._cache.drop(keep=lambda key: key != change.team_id)
