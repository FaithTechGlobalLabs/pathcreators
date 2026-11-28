"""/api/events: create, change and read events (EVT-01), with the capacity estimate (EVT-02)
and each event's audit log (OPS-03).

Who may do what (the API is the authority; the web app only hides links):

* **Create**: FaithTech admins and platform-wide event managers (``require_role``). An event
  manager granted for one event can't create others.
* **Read and change one event**: admins and event managers of that event, or of every event
  (``require_event_role``). Once AI access opens only the name, team limits and spend cap can
  change (409 ``event_locked`` with ``fields``). Edits lock the event's row, so two managers
  saving at once are checked one after the other.
* **List**: the events you manage. Everyone else gets an empty list.

Rule breaks answer 422 ``invalid_event`` with ``fields``: ``{api_field: message}``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from pathcreators.domain.audit import list_entries
from pathcreators.domain.audit.schemas import AuditPageOut, page_out
from pathcreators.domain.events.models import Event
from pathcreators.domain.events.schemas import EventDefaultsOut, EventIn, EventOut, EventPatch
from pathcreators.domain.events.service import (
    EventLockedError,
    EventValidationError,
    capacity_of,
    capacity_of_events,
    create_event,
    get_event,
    list_events,
    update_event,
)
from pathcreators.domain.events.settings import EventSettings
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import (
    CurrentUser,
    Db,
    problem,
    require_event_role,
    require_role,
)
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings

router = APIRouter(prefix="/api/events", tags=["events"])

Creator = Annotated[Principal, Depends(require_role(Role.EVENT_MANAGER))]
Manager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]


def _now() -> datetime:
    return datetime.now(UTC)


def _invalid(error: EventValidationError) -> HTTPException:
    count = len(error.problems)
    message = "1 field needs attention." if count == 1 else f"{count} fields need attention."
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": "invalid_event", "message": message, "fields": error.problems},
    )


def _locked(error: EventLockedError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "event_locked",
            "message": "AI access for this event has opened, so its times, time zone and "
            "default budgets can't change any more.",
            "fields": dict.fromkeys(error.fields, "This can't change once AI access has opened."),
        },
    )


async def _event_or_404(db: Db, event_id: uuid.UUID, *, for_update: bool = False) -> Event:
    event = await get_event(db, event_id, for_update=for_update)
    if event is None:
        raise problem(status.HTTP_404_NOT_FOUND, "not_found", "We can't find that event.")
    return event


def managed_event_ids(principal: Principal) -> set[uuid.UUID] | None:
    """The events ``principal`` manages: ``None`` for all of them, else a set of ids."""
    if principal.has_role(Role.EVENT_MANAGER):
        return None
    return {
        g.event_id
        for g in principal.grants
        if g.role is Role.EVENT_MANAGER and g.event_id is not None
    }


@router.get("", summary="The events you manage, soonest first", response_model=list[EventOut])
async def read_events(user: CurrentUser, db: Db) -> list[EventOut]:
    events = await list_events(db, within=managed_event_ids(user))
    capacity = await capacity_of_events(db, events)
    now = _now()
    return [EventOut.of(e, now=now, capacity=capacity[e.id]) for e in events]


@router.get("/defaults", summary="What a new event starts with", response_model=EventDefaultsOut)
async def read_defaults(user: CurrentUser) -> EventDefaultsOut:
    return EventDefaultsOut(timezone=get_settings(EventSettings).events_default_timezone)


@router.post(
    "",
    summary="Create an event",
    response_model=EventOut,
    status_code=status.HTTP_201_CREATED,
)
async def create(body: EventIn, user: Creator, db: Db) -> EventOut:
    now = _now()
    try:
        event = await create_event(db, body.draft(), actor_id=user.user_id, now=now)
    except EventValidationError as error:
        raise _invalid(error) from None
    capacity = await capacity_of(db, event)
    await db.commit()
    return EventOut.of(event, now=now, capacity=capacity)


@router.get("/{event_id}", summary="One event, with its capacity estimate", response_model=EventOut)
async def read_event(event_id: uuid.UUID, user: Manager, db: Db) -> EventOut:
    event = await _event_or_404(db, event_id)
    return EventOut.of(event, now=_now(), capacity=await capacity_of(db, event))


@router.patch("/{event_id}", summary="Change an event", response_model=EventOut)
async def change_event(event_id: uuid.UUID, body: EventPatch, user: Manager, db: Db) -> EventOut:
    event = await _event_or_404(db, event_id, for_update=True)  # held until commit
    now = _now()
    try:
        await update_event(db, event, body.changes(), actor_id=user.user_id, now=now)
    except EventLockedError as error:
        raise _locked(error) from None
    except EventValidationError as error:
        raise _invalid(error) from None
    capacity = await capacity_of(db, event)
    await db.commit()
    return EventOut.of(event, now=now, capacity=capacity)


@router.get(
    "/{event_id}/audit",
    summary="The event's audit log, newest first",
    response_model=AuditPageOut,
)
async def read_event_audit(
    event_id: uuid.UUID,
    user: Manager,
    db: Db,
    team_id: uuid.UUID | None = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPageOut:
    await _event_or_404(db, event_id)
    entries = await list_entries(db, event_id=event_id, team_id=team_id, before=before, limit=limit)
    return await page_out(db, entries, limit)
