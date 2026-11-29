"""Backfill: hand past events to a subscriber that was added after they were dispatched.

``python -m pathcreators.outbox replay --type team.approved --since 2026-12-01 --subscriber
quota-defaults`` runs that subscriber for every ``team.approved`` event since then that it
hasn't handled yet. Only events the dispatcher has finished with (dispatched or failed) are
replayed; events still waiting reach the new subscriber through normal dispatch.

Each delivery is recorded in ``outbox_deliveries`` as usual, so a replay can be run again
safely (handled events are skipped). Per-aggregate order holds: if one event of a team fails,
later events of that team are skipped this time and the command exits non-zero. The events'
own state (dispatched, attempts) is not touched.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

import structlog
from sqlalchemy import exists, or_, select

from pathcreators.db.session import Database
from pathcreators.outbox.dispatcher import deliver, domain_event
from pathcreators.outbox.models import OutboxDelivery, OutboxEvent
from pathcreators.outbox.registry import (
    Subscriber,
    check_event_type,
    load_subscribers,
    subscriber_registry,
)
from pathcreators.outbox.settings import OutboxSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)


class ReplayError(ValueError):
    """The subscriber or type can't be replayed (unknown, or not subscribed to it)."""


@dataclass
class ReplayReport:
    delivered: int = 0
    skipped: int = 0
    """Held back because an earlier event of the same aggregate failed in this replay."""
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def _subscriber(name: str, type_: str) -> Subscriber:
    load_subscribers()
    found = next((s for s in subscriber_registry.for_type(type_) if s.name == name), None)
    if found is None:
        known = ", ".join(subscriber_registry.names()) or "none"
        raise ReplayError(
            f"No subscriber called {name!r} listens to {type_!r}. Subscribers: {known}."
        )
    return found


async def replay(
    database: Database, *, type_: str, since: datetime, subscriber: str
) -> ReplayReport:
    sub = _subscriber(subscriber, check_event_type(type_))
    limit = get_settings(OutboxSettings).outbox_subscriber_timeout_seconds
    handled = exists().where(
        OutboxDelivery.outbox_event_id == OutboxEvent.id, OutboxDelivery.subscriber == sub.name
    )
    async with database.session() as db:
        rows = (
            (
                await db.execute(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.type == type_,
                        OutboxEvent.occurred_at >= since,
                        or_(
                            OutboxEvent.dispatched_at.is_not(None),
                            OutboxEvent.failed_at.is_not(None),
                        ),
                        ~handled,
                    )
                    .order_by(OutboxEvent.seq)
                )
            )
            .scalars()
            .all()
        )
        events = [domain_event(row, attempt=1) for row in rows]
    report = ReplayReport()
    broken: set[uuid.UUID] = set()
    for event in events:
        if event.aggregate_id is not None and event.aggregate_id in broken:
            report.skipped += 1
            continue
        try:
            await deliver(database, sub, event, limit_seconds=limit)
            report.delivered += 1
        except Exception as error:
            report.failed += 1
            report.errors.append(f"{event.id}: {type(error).__name__}: {error}")
            log.warning(
                "outbox.replay_failed",
                subscriber=sub.name,
                type=event.type,
                outbox_id=str(event.id),
                exc_info=error,
            )
            if event.aggregate_id is not None:
                broken.add(event.aggregate_id)
    return report
