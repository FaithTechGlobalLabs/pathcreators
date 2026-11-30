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

A change writes ``event.updated`` to the outbox (``{"event_id", "changed": [api fields]}``),
so features that copied event settings follow (team AI quotas, E06.S3) and the gateways drop
their cached window.

Also here, for the same people (E06.S4): close AI access early or extend it
(``_window.py``, EVT-03), and suspend or restore a team or a builder (``_access.py``, GW-08).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from pathcreators import outbox
from pathcreators.api.events import _access, _window
from pathcreators.api.events._common import Databases, Manager, _event_or_404, _now
from pathcreators.domain.audit import list_entries
from pathcreators.domain.audit.schemas import AuditPageOut, page_out
from pathcreators.domain.events.schemas import (
    EventDefaultsOut,
    EventIn,
    EventOut,
    EventPatch,
    frame_mode_allowed,
)
from pathcreators.domain.events.service import (
    EventLockedError,
    EventValidationError,
    SpendCapRaiseError,
    capacity_of,
    capacity_of_events,
    create_event,
    list_events,
    update_event,
)
from pathcreators.domain.events.settings import EventSettings
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import (
    CurrentUser,
    Db,
    require_role,
)
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings
from pathcreators.spend.service import event_summaries, event_summary

router = APIRouter(prefix="/api/events", tags=["events"])

Creator = Annotated[Principal, Depends(require_role(Role.EVENT_MANAGER))]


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
    spend = await event_summaries(db, events)
    now = _now()
    return [EventOut.of(e, now=now, capacity=capacity[e.id], spend=spend[e.id]) for e in events]


@router.get("/defaults", summary="What a new event starts with", response_model=EventDefaultsOut)
async def read_defaults(user: CurrentUser) -> EventDefaultsOut:
    return EventDefaultsOut(
        timezone=get_settings(EventSettings).events_default_timezone,
        miro_frame_mode_allowed=frame_mode_allowed(),
    )


def _check_miro_mode(user: Principal, requested: str | None, current: str | None) -> None:
    """One shared Miro board (``frame_per_team``) is a fallback with weaker isolation: only when
    the server allows it, and only an admin may switch an event to it (ADR-007, E08.S1). Its
    lock once AI access opens is the usual event lock (``service.LOCKED_AFTER_OPEN``)."""
    if requested != "frame_per_team" or current == "frame_per_team":
        return
    if not frame_mode_allowed():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "frame_mode_off",
                "message": "This server gives every team its own Miro board. One shared board "
                "isn't switched on.",
            },
        )
    if not user.has_role(Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "admins_only",
                "message": "Only a FaithTech admin can put every team on one shared board, "
                "because every team can then see and edit every other team's frame.",
            },
        )


@router.post(
    "",
    summary="Create an event",
    response_model=EventOut,
    status_code=status.HTTP_201_CREATED,
)
async def create(body: EventIn, user: Creator, db: Db) -> EventOut:
    _check_miro_mode(user, body.miro_mode, None)
    now = _now()
    try:
        event = await create_event(db, body.draft(), actor_id=user.user_id, now=now)
    except EventValidationError as error:
        raise _invalid(error) from None
    capacity = await capacity_of(db, event)
    spend = await event_summary(db, event)
    await db.commit()
    return EventOut.of(event, now=now, capacity=capacity, spend=spend)


@router.get("/{event_id}", summary="One event, with its capacity estimate", response_model=EventOut)
async def read_event(event_id: uuid.UUID, user: Manager, db: Db) -> EventOut:
    event = await _event_or_404(db, event_id)
    return EventOut.of(
        event,
        now=_now(),
        capacity=await capacity_of(db, event),
        spend=await event_summary(db, event),
    )


@router.patch("/{event_id}", summary="Change an event", response_model=EventOut)
async def change_event(
    event_id: uuid.UUID,
    body: EventPatch,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> EventOut:
    event = await _event_or_404(db, event_id, for_update=True)  # held until commit
    _check_miro_mode(user, body.miro_mode, event.miro_mode)
    now = _now()
    try:
        await update_event(
            db,
            event,
            body.changes(),
            actor_id=user.user_id,
            now=now,
            actor_is_admin=user.has_role(Role.ADMIN),
        )
    except EventLockedError as error:
        raise _locked(error) from None
    except SpendCapRaiseError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "spend_cap_admin_only",
                "message": "AI access for this event has opened, so only an admin can raise "
                "the spend cap. You can still lower it.",
                "fields": {"spend_cap_usd": "Only an admin can raise this now."},
            },
        ) from None
    except EventValidationError as error:
        raise _invalid(error) from None
    capacity = await capacity_of(db, event)
    spend = await event_summary(db, event)
    await db.commit()
    background.add_task(outbox.after_commit, database)  # event.updated (E06.S3 quotas)
    return EventOut.of(event, now=now, capacity=capacity, spend=spend)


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


router.include_router(_window.router)
router.include_router(_access.router)
