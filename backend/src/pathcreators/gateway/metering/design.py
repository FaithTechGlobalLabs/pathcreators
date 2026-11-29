"""Design gateway metering: counts per builder, team and event (DES-04), batched.

The design gateway calls ``DesignUsageWriter.add`` once per design request (a dict update,
no I/O). A background task writes what has piled up every ``design_metering_flush_seconds``
(5 s) in **one transaction**: one upsert per (team, builder, tool), adding the batch's counts
in a stable order (no deadlock between replicas). If the database is unreachable the counts
stay in memory and go out with the next flush; ``stop`` flushes what is left.

**Only counts are written** (DES-07): which tool, how many requests were served, failed or
refused, and how many results came back. Never the query, a result or an image.

Reads, for the gateway's quota seed, the console (``api/design_usage.py``) and the spend
model (E13.S3's design slot): ``team_requests_used``, ``event_team_usage``,
``event_requests_used``.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.metering.models import DesignUsage

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
Outcome = Literal["served", "failed", "refused"]
STOP_FLUSH_SECONDS = 10.0
MAX_PENDING_KEYS = 100_000


@dataclass
class _Counts:
    event_id: uuid.UUID
    requests: int = 0
    failed: int = 0
    refused: int = 0
    results: int = 0
    first: datetime | None = None
    last: datetime | None = None

    def merge(self, other: _Counts) -> None:
        self.requests += other.requests
        self.failed += other.failed
        self.refused += other.refused
        self.results += other.results
        firsts = [d for d in (self.first, other.first) if d is not None]
        lasts = [d for d in (self.last, other.last) if d is not None]
        self.first = min(firsts) if firsts else None
        self.last = max(lasts) if lasts else None


Key = tuple[uuid.UUID, uuid.UUID | None, str]
"""(team, builder, tool)."""


class DesignUsageSink:
    """What the design gateway records into. ``DesignUsageWriter`` writes to the database;
    tests use ``MemoryDesignUsage``."""

    def add(
        self,
        *,
        event_id: uuid.UUID,
        team_id: uuid.UUID,
        builder_id: uuid.UUID | None,
        tool: str,
        outcome: Outcome,
        results: int = 0,
    ) -> None:
        raise NotImplementedError


def _counts(event_id: uuid.UUID, outcome: Outcome, results: int, now: datetime) -> _Counts:
    return _Counts(
        event_id=event_id,
        requests=int(outcome == "served"),
        failed=int(outcome == "failed"),
        refused=int(outcome == "refused"),
        results=max(0, results),
        first=now,
        last=now,
    )


class MemoryDesignUsage(DesignUsageSink):
    """Counts kept in memory (tests, a local gateway without a database)."""

    def __init__(self) -> None:
        self.counts: dict[Key, _Counts] = {}

    def add(
        self,
        *,
        event_id: uuid.UUID,
        team_id: uuid.UUID,
        builder_id: uuid.UUID | None,
        tool: str,
        outcome: Outcome,
        results: int = 0,
    ) -> None:
        new = _counts(event_id, outcome, results, datetime.now(UTC))
        self.counts.setdefault((team_id, builder_id, tool), _Counts(event_id)).merge(new)

    def total(self, field: str = "requests") -> int:
        return sum(int(getattr(c, field)) for c in self.counts.values())


class DesignUsageWriter(DesignUsageSink):
    def __init__(self, session: SessionFactory, *, flush_seconds: float = 5.0) -> None:
        self._session = session
        self._flush_seconds = flush_seconds
        self._pending: dict[Key, _Counts] = {}
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    def add(
        self,
        *,
        event_id: uuid.UUID,
        team_id: uuid.UUID,
        builder_id: uuid.UUID | None,
        tool: str,
        outcome: Outcome,
        results: int = 0,
    ) -> None:
        key = (team_id, builder_id, tool[:32])
        if key not in self._pending and len(self._pending) >= MAX_PENDING_KEYS:
            log.error("design_metering.dropped", reason="buffer full")
            return
        new = _counts(event_id, outcome, results, datetime.now(UTC))
        self._pending.setdefault(key, _Counts(event_id)).merge(new)

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="design-usage-writer")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._flush_seconds)
            await self.flush()

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(STOP_FLUSH_SECONDS):
                await self.flush()

    async def flush(self) -> bool:
        """Write everything pending. On failure the counts go back (merged with anything
        added meanwhile) for the next flush."""
        async with self._lock:
            if not self._pending:
                return True
            batch, self._pending = self._pending, {}
            try:
                await self._write(batch.items())
            except IntegrityError:
                # A builder (or team) deleted mid-flight: write each row alone, a missing
                # builder's counts without the builder, and drop a missing team's.
                await self._write_one_by_one(batch)
            except Exception as error:
                self._restore(batch)
                log.error("design_metering.flush_failed", error=type(error).__name__)
                return False
            return True

    def _restore(self, batch: dict[Key, _Counts]) -> None:
        for key, counts in batch.items():
            current = self._pending.get(key)
            if current is None:
                self._pending[key] = counts
            else:
                counts.merge(current)
                self._pending[key] = counts

    async def _write(self, items: Iterable[tuple[Key, _Counts]]) -> None:
        ordered = sorted(items, key=lambda kv: (str(kv[0][0]), str(kv[0][1]), kv[0][2]))
        async with self._session() as db:
            for (team_id, builder_id, tool), c in ordered:
                stmt = insert(DesignUsage).values(
                    id=uuid.uuid4(),
                    event_id=c.event_id,
                    team_id=team_id,
                    builder_id=builder_id,
                    tool=tool,
                    requests=c.requests,
                    failed=c.failed,
                    refused=c.refused,
                    results=c.results,
                    first_used_at=c.first,
                    last_used_at=c.last,
                )
                if builder_id is not None:
                    excluded = stmt.excluded
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["team_id", "builder_id", "tool"],
                        set_={
                            "requests": DesignUsage.requests + excluded.requests,
                            "failed": DesignUsage.failed + excluded.failed,
                            "refused": DesignUsage.refused + excluded.refused,
                            "results": DesignUsage.results + excluded.results,
                            "last_used_at": func.greatest(
                                DesignUsage.last_used_at, excluded.last_used_at
                            ),
                        },
                    )
                await db.execute(stmt)
            await db.commit()

    async def _write_one_by_one(self, batch: dict[Key, _Counts]) -> None:
        dropped = 0
        for (team_id, builder_id, tool), counts in batch.items():
            try:
                await self._write([((team_id, builder_id, tool), counts)])
                continue
            except IntegrityError:
                pass
            except Exception as error:
                self._restore({(team_id, builder_id, tool): counts})
                log.error("design_metering.flush_failed", error=type(error).__name__)
                continue
            try:
                await self._write([((team_id, None, tool), counts)])
            except IntegrityError:
                dropped += 1
        if dropped:
            log.error("design_metering.rows_rejected", rows=dropped)


# --- reads ------------------------------------------------------------------------------------


async def team_requests_used(db: AsyncSession, team_id: uuid.UUID) -> int:
    """Design requests the team has used (the gateway seeds its live counter from this)."""
    total = await db.scalar(
        select(func.coalesce(func.sum(DesignUsage.requests), 0)).where(
            DesignUsage.team_id == team_id
        )
    )
    return int(total or 0)


@dataclass(frozen=True)
class TeamDesignUsage:
    requests: int
    refused: int
    last_used_at: datetime | None


async def event_team_usage(
    db: AsyncSession, event_id: uuid.UUID
) -> dict[uuid.UUID, TeamDesignUsage]:
    """Every team of the event that used the design gateway, in one query."""
    rows = await db.execute(
        select(
            DesignUsage.team_id,
            func.sum(DesignUsage.requests),
            func.sum(DesignUsage.refused),
            func.max(DesignUsage.last_used_at),
        )
        .where(DesignUsage.event_id == event_id)
        .group_by(DesignUsage.team_id)
    )
    return {
        team_id: TeamDesignUsage(int(requests or 0), int(refused or 0), last)
        for team_id, requests, refused, last in rows.all()
    }


async def event_requests_used(db: AsyncSession, event_id: uuid.UUID) -> int:
    """Design requests every team of the event used together (for the spend model)."""
    total = await db.scalar(
        select(func.coalesce(func.sum(DesignUsage.requests), 0)).where(
            DesignUsage.event_id == event_id
        )
    )
    return int(total or 0)
