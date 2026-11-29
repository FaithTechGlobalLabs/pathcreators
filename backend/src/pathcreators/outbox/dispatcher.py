"""Hand outbox events to their subscribers.

``dispatch_due(database)`` is the whole algorithm, and the job runner (E05.S3) calls the same
function, so nothing here changes when it takes over. It handles **one event at a time**:

1. **Claim** (a short transaction): pick the oldest event that is due, not leased by another
   dispatcher, and not held back by an earlier undelivered event of the same aggregate
   (per-aggregate order). ``FOR UPDATE SKIP LOCKED`` keeps two dispatchers from picking the
   same row. Count the attempt and take a **lease** (``claimed_until``), then commit: no row
   lock is held while subscribers run.
2. **Run** every subscriber of its type that hasn't handled it yet, each in its own
   transaction together with its ``outbox_deliveries`` row. A subscriber that fails or times
   out rolls back alone; the others still count.
3. **Finish** (a short transaction, only if the lease is still ours): ``dispatched`` when every
   subscriber has handled it; otherwise retried with exponential backoff, and after
   ``outbox_max_attempts`` marked ``failed`` and logged at error level.

Because the attempt is counted at claim time, a dispatcher that dies mid-way (or an event
whose subscriber crashes the process) still uses up its attempts: once the lease runs out the
event is claimed again, and after the last attempt it is marked ``failed`` instead.

**Who calls it.** After a commit that emitted events, the API calls ``after_commit(database)``
as a FastAPI background task (after the response is sent). ``after_commit`` runs the current
*trigger*. Until the job runner exists the trigger is ``run_in_process``: it drains the
outbox in the API process and keeps a retry timer for what is due later; the API also drains
once at start-up (``pathcreators.api.outbox``). E05.S3 swaps the trigger from its own module,
without editing this one (``README.md``)::

    from pathcreators.outbox import set_dispatch_trigger

    set_dispatch_trigger(enqueue_dispatch_job)
    # ...plus a periodic job calling ``dispatch_due(database)`` for retries and leftovers.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import structlog
from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from pathcreators.db.session import Database
from pathcreators.outbox.models import ERROR_MAX_LENGTH, OutboxDelivery, OutboxEvent
from pathcreators.outbox.registry import (
    DomainEvent,
    Subscriber,
    load_subscribers,
    subscriber_registry,
)
from pathcreators.outbox.settings import OutboxSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

MAX_RETRY_DELAY = timedelta(hours=1)
LEASE_MARGIN = timedelta(seconds=30)
"""Added to the subscribers' time limits, so a lease outlives a slow but healthy run."""
MIN_TIMER_DELAY = timedelta(milliseconds=50)
DELIVERY_UNIQUE = "uq_outbox_deliveries_event_subscriber"
"""One delivery per event and subscriber: the only conflict that means "already delivered"."""


@dataclass
class DispatchReport:
    claimed: int = 0
    dispatched: int = 0
    retrying: int = 0
    failed: int = 0
    deliveries: int = 0
    errors: list[str] = field(default_factory=list)

    def add(self, other: DispatchReport) -> None:
        self.claimed += other.claimed
        self.dispatched += other.dispatched
        self.retrying += other.retrying
        self.failed += other.failed
        self.deliveries += other.deliveries
        self.errors.extend(other.errors)


def retry_delay(attempts: int, base_seconds: float) -> timedelta:
    """5 s, 10 s, 20 s ... doubling after each failed attempt, at most an hour."""
    seconds = base_seconds * (2 ** max(attempts - 1, 0))
    return min(timedelta(seconds=seconds), MAX_RETRY_DELAY)


def _cut(text: str) -> str:
    return text if len(text) <= ERROR_MAX_LENGTH else text[: ERROR_MAX_LENGTH - 1] + "…"


def _describe(sub: Subscriber, error: BaseException) -> str:
    # The type and message only: never a traceback with local values in the database.
    return _cut(f"{sub.name}: {type(error).__name__}: {error}")


def domain_event(row: OutboxEvent, *, attempt: int | None = None) -> DomainEvent:
    return DomainEvent(
        id=row.id,
        seq=row.seq,
        type=row.type,
        payload=dict(row.payload),
        occurred_at=row.occurred_at,
        event_id=row.event_id,
        team_id=row.team_id,
        aggregate_type=row.aggregate_type,
        aggregate_id=row.aggregate_id,
        attempt=row.attempts if attempt is None else attempt,
    )


async def deliver(
    database: Database, sub: Subscriber, event: DomainEvent, *, limit_seconds: float
) -> bool:
    """Run one subscriber and record its delivery, in one transaction. Returns ``False`` if
    the delivery was already recorded (by a dispatcher whose lease ran out, or a replay): the
    subscriber's writes are then rolled back. A subscriber that raises, including an
    ``IntegrityError`` from its own writes, or takes longer than ``limit_seconds``
    (``TimeoutError``) fails: the caller retries it."""
    async with database.session() as db:
        try:
            async with asyncio.timeout(limit_seconds):
                await sub.handler(db, event)
            # Only a conflict on this delivery's own row means "already delivered". Any other
            # error, an IntegrityError from the subscriber's own writes included, is a failure
            # like any other: rolled back, retried, and eventually marked failed.
            recorded = await db.scalar(
                insert(OutboxDelivery)
                .values(outbox_event_id=event.id, subscriber=sub.name)
                .on_conflict_do_nothing(constraint=DELIVERY_UNIQUE)
                .returning(OutboxDelivery.outbox_event_id)
            )
            if recorded is None:
                await db.rollback()
                log.warning(
                    "outbox.delivery_duplicate", subscriber=sub.name, outbox_id=str(event.id)
                )
                return False
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
    return True


def _pending() -> list[ColumnElement[bool]]:
    return [OutboxEvent.dispatched_at.is_(None), OutboxEvent.failed_at.is_(None)]


def _not_held_back() -> ColumnElement[bool]:
    """No earlier event of the same aggregate is still waiting (pending, retrying or
    running). A ``failed`` one no longer holds the others back."""
    earlier = aliased(OutboxEvent)
    return ~exists().where(
        earlier.aggregate_id == OutboxEvent.aggregate_id,
        earlier.seq < OutboxEvent.seq,
        earlier.dispatched_at.is_(None),
        earlier.failed_at.is_(None),
    )


async def _clock(db: AsyncSession, now: datetime | None) -> datetime:
    if now is not None:
        return now
    moment = await db.scalar(select(func.clock_timestamp()))
    if not isinstance(moment, datetime):  # pragma: no cover - Postgres always answers
        raise RuntimeError("the database did not return the time")
    return moment


@dataclass(frozen=True)
class _Claim:
    event: DomainEvent
    lease: datetime
    subscribers: list[Subscriber]


async def _claim(
    database: Database, settings: OutboxSettings, now: datetime | None, report: DispatchReport
) -> _Claim | bool:
    """Claim the next event. ``False``: nothing to do. ``True``: an event was given up on
    (its last attempt never finished); look again."""
    async with database.session() as db:
        clock = await _clock(db, now)
        row = (
            await db.execute(
                select(OutboxEvent)
                .where(
                    *_pending(),
                    OutboxEvent.next_attempt_at <= clock,
                    or_(OutboxEvent.claimed_until.is_(None), OutboxEvent.claimed_until <= clock),
                    _not_held_back(),
                )
                .order_by(OutboxEvent.seq)
                .limit(1)
                .with_for_update(skip_locked=True, of=OutboxEvent)
            )
        ).scalar_one_or_none()
        if row is None:
            return False
        if row.claimed_until is not None:
            # A dispatcher claimed it and never finished (it died, or a subscriber hung it).
            row.last_error = _cut(
                f"attempt {row.attempts} never finished (the dispatcher stopped mid-way)"
            )
            log.warning(
                "outbox.lease_expired", type=row.type, outbox_id=str(row.id), attempt=row.attempts
            )
        if row.attempts >= settings.outbox_max_attempts:
            row.failed_at = clock
            row.claimed_until = None
            await db.commit()
            report.failed += 1
            log.error(
                "outbox.failed",
                type=row.type,
                outbox_id=str(row.id),
                attempts=row.attempts,
                error=row.last_error,
            )
            return True
        subscribers = subscriber_registry.for_type(row.type)
        done = set(
            (
                await db.execute(
                    select(OutboxDelivery.subscriber).where(
                        OutboxDelivery.outbox_event_id == row.id
                    )
                )
            )
            .scalars()
            .all()
        )
        limit = timedelta(seconds=settings.outbox_subscriber_timeout_seconds)
        row.attempts += 1
        row.claimed_until = clock + limit * max(len(subscribers), 1) + LEASE_MARGIN
        claim = _Claim(
            event=domain_event(row),
            lease=row.claimed_until,
            subscribers=[s for s in subscribers if s.name not in done],
        )
        await db.commit()
    report.claimed += 1
    return claim


async def _finish(
    database: Database,
    settings: OutboxSettings,
    claim: _Claim,
    errors: list[str],
    now: datetime | None,
    report: DispatchReport,
) -> None:
    event = claim.event
    async with database.session() as db:
        row = await db.get(OutboxEvent, event.id, with_for_update=True)
        if row is None or row.claimed_until != claim.lease:
            # Our lease ran out and another dispatcher took over: its run decides.
            log.warning("outbox.lease_lost", type=event.type, outbox_id=str(event.id))
            return
        clock = await _clock(db, now)
        row.claimed_until = None
        if not errors:
            row.dispatched_at = clock
            row.last_error = None
            report.dispatched += 1
            log.info(
                "outbox.dispatched",
                type=row.type,
                outbox_id=str(row.id),
                seq=row.seq,
                team_id=str(row.team_id) if row.team_id else None,
                event_id=str(row.event_id) if row.event_id else None,
                attempt=row.attempts,
            )
        else:
            row.last_error = errors[-1]
            report.errors.extend(errors)
            if row.attempts >= settings.outbox_max_attempts:
                row.failed_at = clock
                report.failed += 1
                log.error(
                    "outbox.failed",
                    type=row.type,
                    outbox_id=str(row.id),
                    attempts=row.attempts,
                    error=row.last_error,
                )
            else:
                row.next_attempt_at = clock + retry_delay(
                    row.attempts, settings.outbox_retry_base_seconds
                )
                report.retrying += 1
        await db.commit()


async def dispatch_due(database: Database, *, now: datetime | None = None) -> DispatchReport:
    """Dispatch due events one at a time, up to ``outbox_batch_size`` claims. ``now`` is for
    tests (default: the database's clock)."""
    load_subscribers()
    settings = get_settings(OutboxSettings)
    report = DispatchReport()
    while report.claimed + report.failed < settings.outbox_batch_size:
        claim = await _claim(database, settings, now, report)
        if claim is False:
            break
        if claim is True:
            continue
        errors: list[str] = []
        for sub in claim.subscribers:
            try:
                if await deliver(
                    database,
                    sub,
                    claim.event,
                    limit_seconds=settings.outbox_subscriber_timeout_seconds,
                ):
                    report.deliveries += 1
            except Exception as error:
                errors.append(_describe(sub, error))
                # The traceback, never the payload (it is in the database if needed).
                log.warning(
                    "outbox.subscriber_failed",
                    subscriber=sub.name,
                    type=claim.event.type,
                    outbox_id=str(claim.event.id),
                    attempt=claim.event.attempt,
                    exc_info=error,
                )
        await _finish(database, settings, claim, errors, now, report)
    return report


async def next_retry_in(database: Database) -> timedelta | None:
    """How long until an undelivered event can next be claimed (its backoff or lease ends),
    or ``None`` if there is none. Events held back by an earlier one of their aggregate don't
    count: the earlier one's time does."""
    due = func.greatest(
        OutboxEvent.next_attempt_at,
        func.coalesce(OutboxEvent.claimed_until, OutboxEvent.next_attempt_at),
    )
    async with database.session() as db:
        delay = await db.scalar(
            select(func.min(due) - func.now()).where(*_pending(), _not_held_back())
        )
    if not isinstance(delay, timedelta):
        return None
    return delay if delay > timedelta(0) else timedelta(0)


# --- the trigger (the hook the job runner takes over) -------------------------------------

DispatchTrigger = Callable[[Database], Awaitable[None]]

_retry_task: asyncio.Task[None] | None = None
_retry_at: float | None = None
"""When the pending retry fires, in event-loop time."""


async def drain(database: Database) -> DispatchReport:
    """Dispatch until nothing is due. Returns the totals."""
    total = DispatchReport()
    batch = get_settings(OutboxSettings).outbox_batch_size
    while True:
        report = await dispatch_due(database)
        total.add(report)
        if report.claimed + report.failed < batch:
            return total


def _schedule_retry(database: Database, delay: timedelta) -> None:
    """Make sure a drain runs within ``delay``. An earlier pending retry is kept (it schedules
    the next one when it runs); a later one is replaced by this earlier one."""
    global _retry_task, _retry_at
    loop = asyncio.get_running_loop()
    at = loop.time() + delay.total_seconds()
    if _retry_task is not None and not _retry_task.done():
        if _retry_at is not None and _retry_at <= at:
            return
        _retry_task.cancel()

    async def later() -> None:
        global _retry_task, _retry_at
        await asyncio.sleep(delay.total_seconds())
        # This timer has fired: forget it first, so the drain below can schedule the next.
        if _retry_task is asyncio.current_task():
            _retry_task = None
            _retry_at = None
        await run_in_process(database)

    _retry_task = asyncio.create_task(later(), name="outbox-retry")
    _retry_at = at


def cancel_scheduled_retry() -> asyncio.Task[None] | None:
    """Cancel the in-process retry timer, if any. Returns the cancelled task, so an async
    caller can wait for it to wind down (``stop_scheduled_retry``)."""
    global _retry_task, _retry_at
    task = _retry_task
    if task is not None and not task.done():
        task.cancel()
    _retry_task = None
    _retry_at = None
    return task


async def stop_scheduled_retry() -> None:
    """Cancel the retry timer and wait until it has stopped, connections returned (shutdown,
    tests)."""
    task = cancel_scheduled_retry()
    if task is not None and task is not asyncio.current_task():
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def run_in_process(database: Database) -> None:
    """The default trigger: drain now, in this process, and keep a timer for whatever is due
    later. Never raises: the change that emitted the events has already committed, and the
    events wait safely in the outbox until the next dispatch."""
    try:
        await drain(database)
        if get_settings(OutboxSettings).outbox_in_process_retry:
            delay = await next_retry_in(database)
            if delay is not None:
                _schedule_retry(database, max(delay, MIN_TIMER_DELAY))
    except Exception:
        log.exception("outbox.dispatch_error")


_trigger: DispatchTrigger = run_in_process


def set_dispatch_trigger(trigger: DispatchTrigger | None) -> None:
    """Replace what ``after_commit`` runs (the job runner's hook). ``None`` restores the
    in-process dispatcher."""
    global _trigger
    _trigger = trigger or run_in_process


async def after_commit(database: Database) -> None:
    """Call after committing a transaction that emitted domain events, e.g.
    ``background.add_task(outbox.after_commit, database)`` in an endpoint."""
    await _trigger(database)
