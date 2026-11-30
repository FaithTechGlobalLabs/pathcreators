"""Buffered, batched usage writes: no database write on the request path (GW-05, NFR-06).

The metering sink hands each finished request's record to ``add`` (a list append, no I/O).
A background task writes what has piled up every ``metering_flush_seconds`` (5 s), or at once
when a full batch (500) is waiting, in **one transaction per batch**:

* the rows go into ``ai_usage_records`` (one multi-row ``INSERT``);
* each team's totals in ``team_quotas`` go up by that batch's sums (one ``UPDATE`` per team),
  so the team page and the console read one row;
* what each upstream served each team, per served model, goes up in
  ``ai_usage_upstream_totals`` (one multi-row upsert), so the console's routing panel never
  groups the event's records (E14.S6 R-43).

If the database is unreachable the batch goes back in front of the buffer and is retried on
the next tick; the buffer is bounded (``metering_max_buffer``) and drops its oldest records
beyond that, with an error log. A batch that breaks a constraint (say a builder deleted mid
flight) is retried row by row, so one bad row can't block the rest. ``stop`` flushes what is
left, within a time limit, when the gateway shuts down.

The live quota counters are in Redis and never wait on this; what this loses in a crash (at
most one flush interval of rows) only makes the database totals lag, and the counters are
seeded from them only when Redis itself lost its data.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.metering.models import (
    MODEL_MAX_LENGTH,
    AIUsageRecord,
    AIUsageUpstreamTotal,
)
from pathcreators.gateway.proxy.usage import UsageRecord
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.gateway.quota.service import counts_as_request, quota_tokens

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
STOP_FLUSH_SECONDS = 10.0
MAX_BACKOFF_SECONDS = 60.0


def row_of(record: UsageRecord) -> dict[str, Any]:
    return {
        "record_id": record.record_id,
        "occurred_at": datetime.fromtimestamp(record.started_at, UTC),
        "event_id": record.event_id,
        "team_id": record.team_id,
        "builder_id": record.builder_id,
        "token_id": record.token_id,
        "route": record.route[:40],
        "requested_model": record.requested_model[:MODEL_MAX_LENGTH],
        "served_model": record.served_model[:MODEL_MAX_LENGTH],
        "upstream": record.upstream[:64],
        "status": record.status,
        "outcome": record.outcome[:48],
        "stream": record.stream,
        "complete": record.complete,
        "output_estimated": record.output_estimated,
        "input_tokens": record.input_tokens,
        "output_tokens": record.output_tokens,
        "cache_creation_input_tokens": record.cache_creation_input_tokens,
        "cache_read_input_tokens": record.cache_read_input_tokens,
        "cost_micros": record.cost_micros,
        "price_ref": record.price_ref[:40],
        "request_bytes": record.request_bytes,
        "response_bytes": record.response_bytes,
        "duration_ms": int(record.duration_s * 1000),
        "attempts": [a[:120] for a in record.attempts[:10]],
    }


@dataclass
class _TeamSum:
    cost: int = 0
    tokens: int = 0
    requests: int = 0
    last: datetime | None = None


def team_sums(rows: list[dict[str, Any]]) -> dict[Any, _TeamSum]:
    sums: dict[Any, _TeamSum] = {}
    for row in rows:
        s = sums.setdefault(row["team_id"], _TeamSum())
        s.cost += row["cost_micros"]
        s.tokens += quota_tokens(
            row["input_tokens"], row["output_tokens"], row["cache_creation_input_tokens"]
        )
        if counts_as_request(str(row["route"]), str(row["outcome"])):
            s.requests += 1
        if s.last is None or row["occurred_at"] > s.last:
            s.last = row["occurred_at"]
    return sums


_UPSTREAM_SUMS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "cost_micros",
)


def upstream_sums(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per team, upstream and served model: the batch's requests, tokens and cost, in key
    order (so two replicas lock the same rows in the same order). Rows no upstream served
    are left out, as the routing panel leaves them out."""
    sums: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        if not row["upstream"]:
            continue
        key = (str(row["team_id"]), row["upstream"], row["served_model"])
        total = sums.get(key)
        if total is None:
            total = sums[key] = {
                "team_id": row["team_id"],
                "upstream": row["upstream"],
                "served_model": row["served_model"],
                "event_id": row["event_id"],
                "requests": 0,
                **dict.fromkeys(_UPSTREAM_SUMS, 0),
            }
        total["requests"] += 1
        for name in _UPSTREAM_SUMS:
            total[name] += row[name]
    return [sums[key] for key in sorted(sums)]


async def add_upstream_totals(db: AsyncSession, rows: list[dict[str, Any]]) -> None:
    """Add ``rows`` (already written usage records) to ``ai_usage_upstream_totals``."""
    sums = upstream_sums(rows)
    if not sums:
        return
    stmt = insert(AIUsageUpstreamTotal).values(sums)
    table = AIUsageUpstreamTotal.__table__
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["team_id", "upstream", "served_model"],
            set_={
                name: table.c[name] + stmt.excluded[name] for name in ("requests", *_UPSTREAM_SUMS)
            },
        )
    )


class BufferedUsageWriter:
    def __init__(
        self,
        session: SessionFactory,
        *,
        flush_seconds: float = 5.0,
        batch_size: int = 500,
        max_buffer: int = 50_000,
    ) -> None:
        self._session = session
        self._flush_seconds = flush_seconds
        self._batch = batch_size
        self._max = max_buffer
        self._buffer: deque[dict[str, Any]] = deque()
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self.dropped = 0

    @property
    def pending(self) -> int:
        return len(self._buffer)

    def add(self, record: UsageRecord) -> None:
        if record.team_id is None or record.event_id is None:
            return  # never got past the token check: nobody to charge
        self._buffer.append(row_of(record))
        if len(self._buffer) > self._max:
            self._buffer.popleft()
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 1000 == 0:
                log.error("metering.buffer_full", dropped=self.dropped, kept=self._max)
        if len(self._buffer) >= self._batch:
            self._wake.set()
        self._ensure_running()

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._supervised(), name="metering-writer")

    def _ensure_running(self) -> None:
        """Restart the writer if its task ever died (it shouldn't: see ``_supervised``)."""
        if self._task is not None and self._task.done() and not self._stopping:
            if not self._task.cancelled() and self._task.exception() is not None:
                log.error("metering.writer_died", error=type(self._task.exception()).__name__)
            self._task = asyncio.create_task(self._supervised(), name="metering-writer")

    async def stop(self) -> None:
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        try:
            async with asyncio.timeout(STOP_FLUSH_SECONDS):
                while self._buffer and await self.flush_once():
                    pass
        except TimeoutError:
            log.error("metering.unflushed_at_stop", records=len(self._buffer))

    async def _supervised(self) -> None:
        """Run the flush loop for ever: any error is logged, backed off and the loop goes on."""
        failures = 0
        while True:
            try:
                await self._loop()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                failures += 1
                wait = min(MAX_BACKOFF_SECONDS, self._flush_seconds * 2 ** min(failures, 6))
                log.error("metering.writer_error", error=type(error).__name__, retry_in=wait)
                await asyncio.sleep(wait)

    async def _loop(self) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._flush_seconds):
                    await self._wake.wait()
            self._wake.clear()
            while self._buffer:
                if not await self.flush_once():
                    break  # the database is down: wait for the next tick
                if len(self._buffer) < self._batch:
                    break

    async def flush(self) -> None:
        """Write everything buffered now (tests, shutdown)."""
        while self._buffer and await self.flush_once():
            pass

    async def flush_once(self) -> bool:
        """Write one batch. False if it failed (the batch is back in the buffer)."""
        rows = [self._buffer.popleft() for _ in range(min(self._batch, len(self._buffer)))]
        if not rows:
            return True
        try:
            await self._write(rows)
        except IntegrityError:
            return await self._write_one_by_one(rows)
        except Exception as error:
            self._buffer.extendleft(reversed(rows))
            log.error("metering.flush_failed", error=type(error).__name__, records=len(rows))
            return False
        return True

    async def _write(self, rows: list[dict[str, Any]]) -> None:
        """One transaction: insert the rows (a ``record_id`` already written is skipped, so a
        retry after an unclear failure never counts twice), then add only the rows that
        went in to their teams' totals, in team order (no deadlock between replicas)."""
        async with self._session() as db:
            inserted = set(
                (
                    await db.execute(
                        insert(AIUsageRecord)
                        .values(rows)
                        .on_conflict_do_nothing(index_elements=["record_id"])
                        .returning(AIUsageRecord.record_id)
                    )
                ).scalars()
            )
            new_rows = []
            for row in rows:  # each inserted id once, even if a batch repeats a record
                if row["record_id"] in inserted:
                    inserted.discard(row["record_id"])
                    new_rows.append(row)
            for team_id, s in sorted(team_sums(new_rows).items(), key=lambda kv: str(kv[0])):
                await db.execute(
                    update(TeamQuota)
                    .where(TeamQuota.team_id == team_id, TeamQuota.service == AI)
                    .values(
                        used_micros=TeamQuota.used_micros + s.cost,
                        used_tokens=TeamQuota.used_tokens + s.tokens,
                        used_requests=TeamQuota.used_requests + s.requests,
                        last_used_at=func.greatest(
                            func.coalesce(TeamQuota.last_used_at, s.last), s.last
                        ),
                    )
                )
            await add_upstream_totals(db, new_rows)
            await db.commit()

    async def _write_one_by_one(self, rows: list[dict[str, Any]]) -> bool:
        """After a constraint error: each row on its own, so one bad row (dropped, logged)
        can't block the rest. Any other error puts the unwritten rows back in front."""
        bad = 0
        for index, row in enumerate(rows):
            try:
                await self._write([row])
            except IntegrityError:
                bad += 1
            except Exception as error:
                self._buffer.extendleft(reversed(rows[index:]))
                log.error(
                    "metering.flush_failed", error=type(error).__name__, records=len(rows) - index
                )
                return False
        if bad:
            log.error("metering.rows_rejected", rows=bad)
        return True
