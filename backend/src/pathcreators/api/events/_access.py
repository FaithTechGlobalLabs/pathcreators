"""Suspend or restore AI access for a team or one builder (GW-08).

For admins and managers of that event:

* ``GET  /api/events/{id}/access``: every team, its members, and who is suspended.
* ``POST /api/events/{id}/teams/{team}/suspend`` and ``.../restore``: the whole team.
* ``POST /api/events/{id}/teams/{team}/members/{user}/suspend`` and ``.../restore``: one
  person on that team.

Suspend takes an optional ``reason``. A person's suspension is for the whole event (it survives
leaving and rejoining), and can be restored after they left the team. Each answers the event's
access as it now stands, with ``changed`` false when it already was that way. Audited; both
gateways follow within seconds (``gateway/access/suspensions.py``). 404 ``team_not_found`` /
``member_not_found``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, status

from pathcreators import outbox
from pathcreators.api.events._common import Databases, Manager, _event_or_404
from pathcreators.gateway.access.schemas import (
    AccessChangeOut,
    EventAccessOut,
    SuspendIn,
)
from pathcreators.gateway.access.suspensions import (
    SuspensionError,
    event_access,
    restore,
    suspend,
)
from pathcreators.security.auth.dependencies import Db
from pathcreators.security.auth.roles import Principal

router = APIRouter()

STATUS = {
    "team_not_found": status.HTTP_404_NOT_FOUND,
    "member_not_found": status.HTTP_404_NOT_FOUND,
    "reason_too_long": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def _refused(error: SuspensionError) -> HTTPException:
    detail: dict[str, object] = {"code": error.code, "message": error.message}
    if error.code == "reason_too_long":
        detail["fields"] = {"reason": error.message}
    return HTTPException(status_code=STATUS.get(error.code, 409), detail=detail)


@router.get(
    "/{event_id}/access",
    summary="Teams, their members, and whose AI access is suspended",
    response_model=EventAccessOut,
)
async def read_access(event_id: uuid.UUID, user: Manager, db: Db) -> EventAccessOut:
    await _event_or_404(db, event_id)
    return EventAccessOut.of(event_id, await event_access(db, event_id))


async def _change(
    *,
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    user_id: uuid.UUID | None,
    suspending: bool,
    reason: str | None,
    actor: Principal,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> AccessChangeOut:
    await _event_or_404(db, event_id)
    try:
        if suspending:
            changed = await suspend(
                db,
                event_id=event_id,
                team_id=team_id,
                user_id=user_id,
                actor_id=actor.user_id,
                reason=reason,
            )
        else:
            changed = await restore(
                db, event_id=event_id, team_id=team_id, user_id=user_id, actor_id=actor.user_id
            )
    except SuspensionError as error:
        raise _refused(error) from None
    await db.commit()
    if changed:
        background.add_task(outbox.after_commit, database)  # access.* → gateways
    access = EventAccessOut.of(event_id, await event_access(db, event_id))
    return AccessChangeOut(changed=changed, access=access)


@router.post(
    "/{event_id}/teams/{team_id}/suspend",
    summary="Suspend AI access for a whole team (GW-08)",
    response_model=AccessChangeOut,
)
async def suspend_team(
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    body: SuspendIn,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> AccessChangeOut:
    return await _change(
        event_id=event_id, team_id=team_id, user_id=None, suspending=True, reason=body.reason,
        actor=user, db=db, database=database, background=background,
    )  # fmt: skip


@router.post(
    "/{event_id}/teams/{team_id}/restore",
    summary="Restore a team's AI access (GW-08)",
    response_model=AccessChangeOut,
)
async def restore_team(
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> AccessChangeOut:
    return await _change(
        event_id=event_id, team_id=team_id, user_id=None, suspending=False, reason=None,
        actor=user, db=db, database=database, background=background,
    )  # fmt: skip


@router.post(
    "/{event_id}/teams/{team_id}/members/{user_id}/suspend",
    summary="Suspend one builder's AI access (GW-08)",
    response_model=AccessChangeOut,
)
async def suspend_member(
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    body: SuspendIn,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> AccessChangeOut:
    return await _change(
        event_id=event_id, team_id=team_id, user_id=user_id, suspending=True,
        reason=body.reason, actor=user, db=db, database=database, background=background,
    )  # fmt: skip


@router.post(
    "/{event_id}/teams/{team_id}/members/{user_id}/restore",
    summary="Restore one builder's AI access (GW-08)",
    response_model=AccessChangeOut,
)
async def restore_member(
    event_id: uuid.UUID,
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    user: Manager,
    db: Db,
    database: Databases,
    background: BackgroundTasks,
) -> AccessChangeOut:
    return await _change(
        event_id=event_id, team_id=team_id, user_id=user_id, suspending=False, reason=None,
        actor=user, db=db, database=database, background=background,
    )  # fmt: skip
