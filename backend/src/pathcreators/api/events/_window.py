"""Close AI access early, or extend it (EVT-03): ``/api/events/{id}/window/...``.

For admins and managers of that event. Both lock the event's row, are audited and emit
``event.updated``; every gateway replica follows within seconds (``domain/events/window.py``).

* ``POST /window/close``: AI access ends now. 409 ``window_not_open`` before it opens,
  ``window_already_closed`` after it closed.
* ``POST /window/extend``: a later close (also reopens after an early close, and may run past
  the event's end up to ``window_latest_close``). 422 ``invalid_window`` with
  ``fields.closes_at`` when the time doesn't work.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, status

from pathcreators import outbox
from pathcreators.api.events._common import Databases, Manager, _event_or_404, _now
from pathcreators.domain.events.schemas import EventOut, WindowCloseIn, WindowExtendIn
from pathcreators.domain.events.service import capacity_of
from pathcreators.domain.events.window import WindowError, close_early, extend
from pathcreators.security.auth.dependencies import Db
from pathcreators.spend.service import event_summary

router = APIRouter()


def _refused(error: WindowError) -> HTTPException:
    if error.field is not None:
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": error.code,
                "message": error.message,
                "fields": {error.field: error.message},
            },
        )
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"code": error.code, "message": error.message},
    )


@router.post(
    "/{event_id}/window/close",
    summary="Close AI access now (EVT-03)",
    response_model=EventOut,
)
async def close_window(
    event_id: uuid.UUID,
    body: WindowCloseIn,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> EventOut:
    event = await _event_or_404(db, event_id, for_update=True)
    now = _now()
    try:
        await close_early(db, event, actor_id=user.user_id, now=now, reason=body.reason)
    except WindowError as error:
        raise _refused(error) from None
    capacity = await capacity_of(db, event)
    spend = await event_summary(db, event)
    await db.commit()
    background.add_task(outbox.after_commit, database)  # event.updated → gateways
    return EventOut.of(event, now=now, capacity=capacity, spend=spend)


@router.post(
    "/{event_id}/window/extend",
    summary="Keep AI access open longer, or reopen it (EVT-03)",
    response_model=EventOut,
)
async def extend_window(
    event_id: uuid.UUID,
    body: WindowExtendIn,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> EventOut:
    event = await _event_or_404(db, event_id, for_update=True)
    now = _now()
    try:
        await extend(db, event, body.closes_at, actor_id=user.user_id, now=now, reason=body.reason)
    except WindowError as error:
        raise _refused(error) from None
    capacity = await capacity_of(db, event)
    spend = await event_summary(db, event)
    await db.commit()
    background.add_task(outbox.after_commit, database)
    return EventOut.of(event, now=now, capacity=capacity, spend=spend)
