"""/api/me: the signed-in person's own views (X-10).

* ``GET /api/me/home``: the home dashboard, role-aware. A builder or leader gets their current
  team (live event first), its ``next_action`` and a status strip: deploy state, whether the
  environment is ready, AI budget used with the binding limit named, and the AI window (the page
  counts down to ``closes_at``). Event managers and admins also get the events they manage, with
  team counts and what needs them. See ``pathcreators/home``.

Anyone signed in; it only ever shows the person's own teams and the events they manage.
The answer carries an ``ETag`` and ``Cache-Control: private, max-age=15``; a request with a
matching ``If-None-Match`` gets ``304`` with no body.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import Response

from pathcreators.api.events import managed_event_ids
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.users.roles import Role
from pathcreators.home.schemas import HomeOut
from pathcreators.home.service import home
from pathcreators.security.auth.dependencies import CurrentUser, Db

router = APIRouter(prefix="/api/me", tags=["me"])

MAX_AGE_SECONDS = 15


def utcnow() -> datetime:
    return datetime.now(UTC)


def _etag(body: bytes) -> str:
    return '"' + hashlib.sha256(body).hexdigest()[:32] + '"'


def _matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    tags = {t.strip().removeprefix("W/") for t in header.split(",")}
    return "*" in tags or etag in tags


@router.get(
    "/home",
    response_model=HomeOut,
    summary="Your home dashboard: your current team and next step, or the events you manage",
    responses={304: {"description": "Unchanged since the ETag you sent"}},
)
async def read_home(request: Request, user: CurrentUser, db: Db) -> Response:
    managed = managed_event_ids(user)
    out = await home(
        db,
        user.user_id,
        is_admin=user.has_role(Role.ADMIN),
        managed=managed,
        manages_any=managed is None or bool(managed),
        matrix=device_matrix(),
        now=utcnow(),
    )
    body = out.model_dump_json().encode()
    etag = _etag(body)
    headers = {
        "ETag": etag,
        "Cache-Control": f"private, max-age={MAX_AGE_SECONDS}",
        "Vary": "Cookie",
    }
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)
