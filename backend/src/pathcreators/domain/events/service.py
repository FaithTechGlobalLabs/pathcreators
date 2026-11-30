"""Create, change and read events. Every create and change is written to the audit log.

Functions here never commit; the API commits once the change and its audit entry are both
in the session.

What can change when (EVT-01, coordinator decision 2026-11-29):

* Until AI access opens, everything.
* Once it has opened, only the name, the team limits, the spend cap and auto-approval
  (E05.S4). The times, the time zone, the default quotas and the Miro mode (E08.S1) are
  locked; closing AI access early or extending it is ``window.py`` (E06.S4, EVT-03), which
  reuses ``validation.validate``.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.domain import audit
from pathcreators.domain.events.capacity import (
    CapacityEstimate,
    EventLoad,
    estimate,
    get_capacity_provider,
    peak_factor,
)
from pathcreators.domain.events.models import SLUG_BASE_LENGTH, Event
from pathcreators.domain.events.validation import (
    EventDraft,
    api_field,
    clean_name,
    validate,
)
from pathcreators.spend.costs import spend_problem

DRAFT_FIELDS: tuple[str, ...] = tuple(f.name for f in dataclasses.fields(EventDraft))

EDITABLE_AFTER_OPEN: frozenset[str] = frozenset(
    {"name", "max_teams", "max_team_size", "spend_cap_usd", "auto_approve_teams"}
)
"""Fields that can still change once AI access has opened."""

LOCKED_AFTER_OPEN: tuple[str, ...] = tuple(f for f in DRAFT_FIELDS if f not in EDITABLE_AFTER_OPEN)

SPEND_FIELDS: frozenset[str] = frozenset(
    {"spend_cap_usd", "window_opens_at", "window_closes_at", "quota_design_requests"}
)
"""Fields a team's fixed costs or the cap depend on (COST-01, ``pathcreators/spend``)."""


class EventStatus(StrEnum):
    UPCOMING = "upcoming"
    """AI access hasn't opened yet. Everything can still change."""
    OPEN = "open"
    """AI access is open."""
    ENDED = "ended"
    """AI access has closed."""


class EventValidationError(ValueError):
    """The event breaks one or more rules. ``problems`` is ``{api_field: message}``."""

    def __init__(self, problems: Mapping[str, str]) -> None:
        super().__init__(f"{len(problems)} field(s) need attention")
        self.problems = dict(problems)


class SpendCapRaiseError(PermissionError):
    """Only an admin may raise the spend cap once AI access has opened (E14.S6 R-20)."""


class EventLockedError(RuntimeError):
    """AI access has opened, so these fields can no longer change."""

    def __init__(self, fields: Sequence[str]) -> None:
        super().__init__(f"locked once AI access opens: {', '.join(fields)}")
        self.fields = [api_field(f) for f in fields]


def status_of(event: Event, now: datetime) -> EventStatus:
    if now < event.window_opens_at:
        return EventStatus.UPCOMING
    if now < event.window_closes_at:
        return EventStatus.OPEN
    return EventStatus.ENDED


def locked_fields(event: Event, now: datetime) -> tuple[str, ...]:
    """Draft fields that can't change any more: none until AI access opens (EVT-01)."""
    return () if now < event.window_opens_at else LOCKED_AFTER_OPEN


def draft_of(event: Event) -> EventDraft:
    return EventDraft(**{name: getattr(event, name) for name in DRAFT_FIELDS})


def load_of(event: Event | EventDraft) -> EventLoad:
    hours = (event.window_closes_at - event.window_opens_at).total_seconds() / 3600
    return EventLoad(
        max_teams=event.max_teams,
        max_team_size=event.max_team_size,
        quota_ai_tokens=event.quota_ai_tokens,
        quota_ai_requests=event.quota_ai_requests,
        quota_design_requests=event.quota_design_requests,
        window_hours=hours,
    )


def _overlaps(a: Event, b: Event) -> bool:
    return a.window_opens_at < b.window_closes_at and b.window_opens_at < a.window_closes_at


async def capacity_of_events(
    db: AsyncSession, events: Sequence[Event]
) -> dict[uuid.UUID, CapacityEstimate]:
    """Capacity estimates for ``events``, each including every event that overlaps it (D-04),
    whether or not the caller can see that event. One query for all of them."""
    if not events:
        return {}
    capacity = await get_capacity_provider().upstream_capacity(db)
    peak = peak_factor()
    every = list((await db.execute(select(Event))).scalars().all())
    return {
        event.id: estimate(
            load_of(event),
            capacity,
            peak=peak,
            overlapping=[load_of(o) for o in every if o.id != event.id and _overlaps(o, event)],
        )
        for event in events
    }


async def capacity_of(db: AsyncSession, event: Event) -> CapacityEstimate:
    return (await capacity_of_events(db, [event]))[event.id]


def _audit_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _audit_fields(draft: EventDraft) -> dict[str, Any]:
    return {api_field(k): _audit_value(v) for k, v in dataclasses.asdict(draft).items()}


def slug_base(name: str) -> str:
    """The event's name as one DNS label (ASCII, lower case); the database adds ``-2``… on a
    collision (migration ``099e187d890c``)."""
    from pathcreators.orchestrator.state.names import slug

    return slug(name, SLUG_BASE_LENGTH) or "event"


async def _slug_may_follow_name(db: AsyncSession, event: Event, now: datetime) -> bool:
    """A rename changes the slug only while nothing has been handed out under it: before AI
    access opens and before any team environment (web address) exists."""
    if now >= event.window_opens_at:
        return False
    handed_out = await db.scalar(
        text("SELECT EXISTS (SELECT 1 FROM team_environments WHERE event_id = :id)"),
        {"id": event.id},
    )
    return not handed_out


async def _check_spend(
    db: AsyncSession,
    draft: EventDraft,
    problems: dict[str, str],
    *,
    event_id: uuid.UUID | None = None,
    previous: EventDraft | None = None,
) -> None:
    """COST-01: the spend cap must cover a team's fixed costs from set-up to teardown plus the
    minimum AI budget; what is left is its AI budget. Checked once the rest is valid, and on a
    change only when the cap, the window or the design quota moves, so a later price rise never
    blocks an unrelated edit (the console flags the event instead). A change that doesn't make
    an over-cap event worse (a higher cap, a shorter window) is allowed."""
    problem = await spend_problem(db, draft, event_id=event_id, previous=previous)
    if problem:
        problems["spend_cap_usd"] = problem


async def create_event(
    db: AsyncSession, draft: EventDraft, *, actor_id: uuid.UUID, now: datetime
) -> Event:
    """Check ``draft`` and add the event. Raises ``EventValidationError``. Does not commit."""
    draft = dataclasses.replace(draft, name=clean_name(draft.name))
    problems = validate(draft, now)
    if not problems:
        await _check_spend(db, draft, problems)
    if problems:
        raise EventValidationError(problems)
    event = Event(
        id=uuid.uuid4(),
        created_by_user_id=actor_id,
        slug=slug_base(draft.name),  # the database makes it unique
        **dataclasses.asdict(draft),
    )
    db.add(event)
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="event.created",
        target_type="event",
        target_id=event.id,
        event_id=event.id,
        details={"fields": _audit_fields(draft)},
    )
    await db.flush()
    await db.refresh(event)  # load the database's created_at / updated_at
    return event


async def update_event(
    db: AsyncSession,
    event: Event,
    changes: Mapping[str, Any],
    *,
    actor_id: uuid.UUID,
    now: datetime,
    actor_is_admin: bool = False,
) -> dict[str, dict[str, Any]]:
    """Apply ``changes`` (draft field names) to ``event`` and audit what changed.

    Load ``event`` with ``get_event(..., for_update=True)`` in the same transaction, so a
    concurrent edit waits and this one is checked against what is really stored.

    Returns ``{api_field: {"from": old, "to": new}}``; empty if nothing changed, in which case
    nothing is written. Raises ``EventLockedError`` for a field that is locked because AI
    access has opened, ``SpendCapRaiseError`` when someone other than an admin raises the spend
    cap after that (lowering it is always allowed: it can only save money), and
    ``EventValidationError`` if the result breaks a rule. Does not commit.
    """
    unknown = set(changes) - set(DRAFT_FIELDS)
    if unknown:
        raise ValueError(f"not event fields: {sorted(unknown)}")
    current = draft_of(event)
    merged = dataclasses.replace(current, **changes)
    merged = dataclasses.replace(merged, name=clean_name(merged.name))
    changed = {
        name: (getattr(current, name), getattr(merged, name))
        for name in DRAFT_FIELDS
        if getattr(current, name) != getattr(merged, name)
    }
    if not changed:
        return {}
    locked = [name for name in changed if name in locked_fields(event, now)]
    if locked:
        raise EventLockedError(locked)
    if (
        "spend_cap_usd" in changed
        and merged.spend_cap_usd > current.spend_cap_usd
        and now >= event.window_opens_at
        and not actor_is_admin
    ):
        raise SpendCapRaiseError("only an admin may raise the spend cap once AI access opens")
    problems = validate(merged, now, previous=current)
    if not problems and SPEND_FIELDS.intersection(changed):
        await _check_spend(db, merged, problems, event_id=event.id, previous=current)
    if problems:
        raise EventValidationError(problems)
    for name, (_, new) in changed.items():
        setattr(event, name, new)
    if "name" in changed and await _slug_may_follow_name(db, event, now):
        event.slug = slug_base(merged.name)
    diff = {
        api_field(name): {"from": _audit_value(old), "to": _audit_value(new)}
        for name, (old, new) in changed.items()
    }
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="event.updated",
        target_type="event",
        target_id=event.id,
        event_id=event.id,
        details={"changed": diff},
    )
    # Features that copied event settings (team AI quotas, E06.S3) re-derive from them.
    await outbox.emit(
        db,
        "event.updated",
        payload={"event_id": event.id, "changed": sorted(diff)},
        aggregate=("event", event.id),
        event_id=event.id,
    )
    await db.flush()
    await db.refresh(event)
    return diff


async def list_events(
    db: AsyncSession, *, within: Collection[uuid.UUID] | None = None
) -> list[Event]:
    """Events, soonest first. ``within`` limits them to those ids (``None``: every event)."""
    query = select(Event).order_by(Event.starts_at, Event.name)
    if within is not None:
        if not within:
            return []
        query = query.where(Event.id.in_(list(within)))
    return list((await db.execute(query)).scalars().all())


async def get_event(
    db: AsyncSession, event_id: uuid.UUID, *, for_update: bool = False
) -> Event | None:
    """One event. ``for_update`` locks its row until the transaction ends (the edit path)."""
    query = select(Event).where(Event.id == event_id)
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


# Deleting events: there is no delete path yet. When one is added (E13 close), record an
# ``event.deleted`` entry with the acting user in the same transaction. The per-event manager
# grants the delete cascades to are audited by a database trigger
# (``events_audit_cascaded_grants``), so they never disappear silently.
