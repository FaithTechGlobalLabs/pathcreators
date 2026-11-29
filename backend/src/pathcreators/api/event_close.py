"""/api/event-close: the team page's view of its event's AI access times (E13.S1).

* ``GET /teams/{team_id}/window``: when AI access opens and closes, in the event's time zone,
  and whether it is upcoming, open or closed (closed early included).

Members of the team only; anyone else gets 404. The feature lives in
``pathcreators.event_close``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Response

from pathcreators.event_close.window_view import NotFoundError, TeamWindowOut, team_window
from pathcreators.security.auth.dependencies import CurrentUser, Db, problem

router = APIRouter(prefix="/api/event-close", tags=["event-close"])


@router.get(
    "/teams/{team_id}/window",
    response_model=TeamWindowOut,
    summary="When your team's AI access opens and closes",
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def get_team_window(
    team_id: uuid.UUID, user: CurrentUser, db: Db, response: Response
) -> TeamWindowOut:
    try:
        out = await team_window(db, team_id, user.user_id, now=datetime.now(UTC))
    except NotFoundError:
        raise problem(404, "not_found", "We can't find that team.") from None
    response.headers["Cache-Control"] = "no-store"
    return out


__all__ = ["router"]
