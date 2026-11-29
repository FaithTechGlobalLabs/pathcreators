"""Apply an event's access cut-off once its AI window has closed (E13.S1, CLS-01, CLS-03).

The worker's ``event_close.cut_off`` job (``event_close/jobs.py``) calls ``close_due_events``
every minute. The gateways already refuse every request from the second the window closes
(``source.py``), so access ends on time whatever this job does. The cut-off itself waits until
the window has been closed for longer than the builder-token grace period
(``builder_token_grace_seconds``, 1 hour): a manager who closes early and then extends within
that time simply restores access, with the same tokens (E06.S1, E06.S4). For each event whose
window closed, at its time or early (EVT-03), more than ``grace`` and less than ``lookback``
ago:

1. lock the event row (an extension running at the same moment waits, then sees the close;
   a close that finds the window reopened does nothing);
2. record the close in ``access_closures`` (once per ``(event, window_closes_at)``);
3. revoke every live builder token of the event through E06.S1's ``revoke_tokens`` (one call
   per team, each audited as ``builder_token.revoked`` by the ``event-close`` system actor),
   and remember which tokens it revoked (``closed_builder_tokens``), so the gateways keep
   answering "event closed" for them (``closed.py``);
4. the first time only: audit ``event.access_closed`` and emit the ``event.access_closed``
   domain event (gateway caches drop at once; E13.S2's close policy starts from it).

All of it commits in one transaction per event. **Idempotent**: a re-run finds the closure
and no live token, and does nothing; a token that somehow appears later (none should: no new
sign-ins once the window has closed, E13.S1) is revoked by the next run, under the same close.

**Extending after the cut-off** (EVT-03) reopens AI access but never brings a revoked token
back (E06.S1): builders run ``creator login`` again, and the gateway tells them so. When the
extended window closes, that is a new close: a new row, and the new tokens are revoked.

Repos, apps and databases are not touched here: they follow the close policy (D-10, E13.S2).

Tokens are revoked with the reason ``event_closed``, by the ``system:event-close`` actor;
``closed_builder_tokens`` says which close revoked each one.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import structlog
from sqlalchemy import exists, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.gateway.window.models import AccessClosure, ClosedBuilderToken
from pathcreators.security.device.models import BuilderToken, RevokedReason
from pathcreators.security.device.service import revoke_tokens

log = structlog.get_logger(__name__)

ACTOR = audit.Actor.system("event-close")
REVOKED_REASON = RevokedReason.EVENT_CLOSED
EVENT_TYPE = "event.access_closed"


@dataclass(frozen=True)
class ClosedEvent:
    event_id: uuid.UUID
    closure_id: uuid.UUID
    first_time: bool
    """This run recorded the close (and emitted ``event.access_closed``)."""
    tokens_revoked: int


@dataclass
class CloseReport:
    closed: list[ClosedEvent] = field(default_factory=list)

    @property
    def newly_closed(self) -> int:
        return sum(1 for c in self.closed if c.first_time)

    @property
    def tokens_revoked(self) -> int:
        return sum(c.tokens_revoked for c in self.closed)


async def due_events(
    db: AsyncSession, *, now: datetime, grace: timedelta, lookback: timedelta
) -> list[uuid.UUID]:
    """Events whose window closed more than ``grace`` (and less than ``lookback``) ago and
    whose close is not yet recorded, or that still have an unrevoked builder token."""
    recorded = exists().where(
        AccessClosure.event_id == Event.id,
        AccessClosure.window_closes_at == Event.window_closes_at,
    )
    live_token = exists().where(
        BuilderToken.event_id == Event.id, BuilderToken.revoked_at.is_(None)
    )
    rows = await db.scalars(
        select(Event.id)
        .where(
            Event.window_closes_at <= now - grace,
            Event.window_closes_at > now - lookback,
            or_(~recorded, live_token),
        )
        .order_by(Event.window_closes_at, Event.id)
    )
    return list(rows)


async def close_event(
    db: AsyncSession, event_id: uuid.UUID, *, now: datetime, grace: timedelta
) -> ClosedEvent | None:
    """Apply the cut-off to one event (module docstring). Doesn't commit. ``None`` if the
    event is gone, its window is open again, or it closed less than ``grace`` ago."""
    event = (
        await db.execute(select(Event).where(Event.id == event_id).with_for_update())
    ).scalar_one_or_none()
    if event is None or event.window_closes_at + grace > now:
        return None
    early = event.window_closed_early_at is not None
    created = await db.scalar(
        insert(AccessClosure)
        .values(
            event_id=event.id,
            window_closes_at=event.window_closes_at,
            early=early,
            closed_at=now,
            tokens_revoked=0,
        )
        .on_conflict_do_nothing(constraint="uq_access_closures_once")
        .returning(AccessClosure.id)
    )
    closure_id = created or await db.scalar(
        select(AccessClosure.id).where(
            AccessClosure.event_id == event.id,
            AccessClosure.window_closes_at == event.window_closes_at,
        )
    )
    if closure_id is None:  # pragma: no cover - inserted, or there already under the row lock
        raise RuntimeError("the event's closure row is missing")

    teams = await db.scalars(
        select(BuilderToken.team_id)
        .where(BuilderToken.event_id == event.id, BuilderToken.revoked_at.is_(None))
        .distinct()
        .order_by(BuilderToken.team_id)
    )
    revoked = 0
    for team_id in list(teams):
        revoked += await revoke_tokens(
            db, team_id=team_id, reason=REVOKED_REASON, now=now, actor=ACTOR
        )
    if revoked:
        # Exactly the rows ``revoke_tokens`` just stamped: this event, this instant, this reason.
        await db.execute(
            insert(ClosedBuilderToken)
            .from_select(
                ["token_id", "closure_id"],
                select(BuilderToken.id, literal(closure_id)).where(
                    BuilderToken.event_id == event.id,
                    BuilderToken.revoked_at == now,
                    BuilderToken.revoked_reason == REVOKED_REASON.value,
                ),
            )
            .on_conflict_do_nothing()
        )
        await db.execute(
            update(AccessClosure)
            .where(AccessClosure.id == closure_id)
            .values(tokens_revoked=AccessClosure.tokens_revoked + revoked)
        )
    if created is not None:
        details = {
            "window_closes_at": event.window_closes_at.isoformat(),
            "early": early,
            "tokens_revoked": revoked,
        }
        await audit.record(
            db,
            actor=ACTOR,
            action=EVENT_TYPE,
            target_type="event",
            target_id=event.id,
            event_id=event.id,
            details=details,
        )
        await outbox.emit(
            db,
            EVENT_TYPE,
            payload={"event_id": event.id, "closure_id": closure_id, **details},
            aggregate=("event", event.id),
            event_id=event.id,
        )
    return ClosedEvent(
        event_id=event.id,
        closure_id=closure_id,
        first_time=created is not None,
        tokens_revoked=revoked,
    )


async def close_due_events(
    database: Database,
    *,
    now: datetime,
    grace: timedelta,
    lookback: timedelta,
    event_id: uuid.UUID | None = None,
) -> CloseReport:
    """Close every due event, each in its own transaction. Asks for outbox dispatch after a
    commit that emitted ``event.access_closed``."""
    report = CloseReport()
    async with database.session() as db:
        due = await due_events(db, now=now, grace=grace, lookback=lookback)
    if event_id is not None:
        due = [e for e in due if e == event_id]
    for found in due:
        async with database.session() as db:
            closed = await close_event(db, found, now=now, grace=grace)
            await db.commit()
        if closed is None:
            continue
        report.closed.append(closed)
        log.info(
            "event_close.access_closed" if closed.first_time else "event_close.late_tokens_revoked",
            event_id=str(closed.event_id),
            tokens_revoked=closed.tokens_revoked,
        )
    if report.newly_closed:
        await outbox.after_commit(database)
    return report
