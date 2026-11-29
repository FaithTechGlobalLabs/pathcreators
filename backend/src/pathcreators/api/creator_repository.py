"""/api/creator/repository: the builder's team repository and their own GitHub invitation, for
``creator setup`` and ``creator doctor`` (INS-06, INS-10).

Creator (``Authorization: Bearer <builder token>``, no cookies):

* ``GET  /api/creator/repository``: the repository's addresses once GitHub has created it
  (page, clone address, where to accept the invitation) and this builder's invitation status.
* ``POST /api/creator/repository/resend``: a fresh invitation for this builder (an expired or
  lost one), under the team page's daily limit. Audited.

The token reaches only its own team, as its owner (``team_repos.service.TokenHolder``): no
event roles, and nobody else's invitation. Creator never receives a GitHub credential here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from pathcreators.db.session import Database, get_database
from pathcreators.integrations.github import GitHubDep
from pathcreators.security.auth.dependencies import Db
from pathcreators.security.device.lookup import find_live_token
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import get_settings
from pathcreators.team_repos import creator
from pathcreators.team_repos.schemas import CreatorRepositoryOut
from pathcreators.team_repos.service import TeamRepoError, TokenHolder
from pathcreators.team_repos.settings import TeamRepoSettings

router = APIRouter(prefix="/api/creator/repository", tags=["creator"])

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
DatabaseDep = Annotated[Database, Depends(get_database)]


@dataclass(frozen=True)
class BuilderSession:
    holder: TokenHolder
    team_id: uuid.UUID


def _not_signed_in(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "not_signed_in", "message": message},
        headers={"WWW-Authenticate": 'Bearer realm="pathcreators"', **NO_STORE},
    )


async def builder_session(request: Request, db: Db) -> BuilderSession:
    """The live builder token on the request, as ``GET /api/creator/me`` checks it."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise _not_signed_in("This computer isn't signed in. Run `creator login`.")
    settings = get_settings(DeviceAuthSettings)
    pepper = settings.pepper()
    if pepper is None:
        raise _not_signed_in("Creator sign-in isn't set up on this server yet.")
    live = await find_live_token(
        db, pepper, value.strip(), now=datetime.now(UTC), grace=settings.grace()
    )
    if live is None:
        raise _not_signed_in(
            "Your sign-in isn't valid any more (it expired, was signed out, or your team "
            "changed). Run `creator login` to sign in again."
        )
    return BuilderSession(holder=TokenHolder(live.row.user_id), team_id=live.row.team_id)


Builder = Annotated[BuilderSession, Depends(builder_session)]


def _fail(exc: TeamRepoError) -> HTTPException:
    return HTTPException(
        status_code=exc.status,
        detail={"code": exc.code, "message": exc.message},
        headers=NO_STORE,
    )


async def _mine(db: Db, who: BuilderSession, response: Response) -> CreatorRepositoryOut:
    db.expire_all()
    response.headers.update(NO_STORE)
    try:
        return await creator.mine(
            db, who.team_id, who.holder, settings=get_settings(TeamRepoSettings)
        )
    except TeamRepoError as exc:
        raise _fail(exc) from None


@router.get(
    "",
    summary="This builder's team repository and GitHub invitation (`creator setup`)",
    responses={401: {"description": "No valid builder token"}},
)
async def my_repository(db: Db, who: Builder, response: Response) -> CreatorRepositoryOut:
    return await _mine(db, who, response)


@router.post(
    "/resend",
    summary="Send this builder a fresh GitHub invitation (`creator repo resend-invite`)",
    responses={401: {"description": "No valid builder token"}},
)
async def resend_my_invite(
    db: Db, database: DatabaseDep, github: GitHubDep, who: Builder, response: Response
) -> CreatorRepositoryOut:
    try:
        await creator.resend_mine(
            database, github, who.team_id, who.holder, settings=get_settings(TeamRepoSettings)
        )
    except TeamRepoError as exc:
        raise _fail(exc) from None
    return await _mine(db, who, response)


__all__ = ["router"]
