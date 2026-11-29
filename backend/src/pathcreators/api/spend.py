"""/api/spend: the cost model's prices and each event's spend breakdown (COST-01, COST-03).

* ``GET /api/spend/events/{event_id}``: per approved team and for the event, AI (actual),
  design (null until E10), hosting, database and CI (estimates for the AI access window), with
  the prices used. Admins and managers of that event only (403 for anyone else).
* ``GET /api/spend/prices``: the prices, each marked as an estimate until confirmed. Admins
  and platform-wide event managers.
* ``PUT /api/spend/prices/{key}``: change one price (admins only). Audited. Team AI budgets on
  their event's defaults follow at once in events whose AI access hasn't opened; open events
  keep the prices they opened with. ``?dry_run=true`` answers what would change (events, team
  budgets, events whose cap would no longer cover the fixed costs) and saves nothing.

See ``pathcreators/spend``. Answers are never cached by shared caches.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.users.roles import Role
from pathcreators.security.auth.dependencies import (
    Db,
    problem,
    require_event_role,
    require_role,
)
from pathcreators.security.auth.roles import Principal
from pathcreators.spend.schemas import (
    EventSpendOut,
    SpendPriceChangeOut,
    SpendPriceIn,
    SpendPriceOut,
)
from pathcreators.spend.service import UnknownPriceError, event_spend, list_prices, set_price

router = APIRouter(prefix="/api/spend", tags=["spend"])

EventManager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]
Manager = Annotated[Principal, Depends(require_role(Role.EVENT_MANAGER))]
Admin = Annotated[Principal, Depends(require_role(Role.ADMIN))]
NO_STORE = "no-store"


@router.get(
    "/events/{event_id}",
    summary="What the event's teams cost: AI so far, and estimates (event managers)",
    response_model=EventSpendOut,
    responses={
        403: {"description": "Not a manager of this event"},
        404: {"description": "No such event"},
    },
)
async def read_event_spend(
    event_id: uuid.UUID, user: EventManager, db: Db, response: Response
) -> EventSpendOut:
    event = await db.get(Event, event_id)
    if event is None:
        raise problem(404, "not_found", "We can't find that event.")
    response.headers["Cache-Control"] = NO_STORE
    return await event_spend(db, event)


@router.get("/prices", summary="The cost model's prices", response_model=list[SpendPriceOut])
async def read_prices(user: Manager, db: Db, response: Response) -> list[SpendPriceOut]:
    response.headers["Cache-Control"] = NO_STORE
    return await list_prices(db)


@router.put(
    "/prices/{key}",
    summary="Change one price of the cost model (admins)",
    response_model=SpendPriceChangeOut,
    responses={404: {"description": "No such price"}, 422: {"description": "Out of range"}},
)
async def change_price(
    key: str,
    body: SpendPriceIn,
    user: Admin,
    db: Db,
    dry_run: Annotated[bool, Query(description="Answer what would change; save nothing")] = False,
) -> SpendPriceChangeOut:
    try:
        change = await set_price(
            db,
            key,
            body.value,
            confirmed=body.confirmed,
            note=body.note,
            actor=audit.Actor.user(user.user_id),
            now=datetime.now(UTC),
        )
    except UnknownPriceError:
        raise problem(404, "not_found", "There is no price with that name.") from None
    except ValueError as error:
        raise problem(422, "invalid_price", str(error)) from None
    if dry_run:
        await db.rollback()
    else:
        await db.commit()
    return SpendPriceChangeOut(
        price=change.price,
        dry_run=dry_run,
        events=change.events,
        events_over_cap=change.events_over_cap,
    )
