"""/api/team-repository: the team's GitHub repository on the team page (GIT-01 … GIT-03,
GIT-05, TBX-01).

* ``GET  /teams/{team_id}``: where the repository stands, the name suggestion, builders whose
  GitHub username is missing or unconfirmed, and every member's invitation status. Members,
  the event's managers and admins.
* ``POST /teams/{team_id}``: **Create repository** (the leader, once the environment is
  ``AwaitingRepo``; again after a failure). Recorded for the worker, which creates it; the page
  polls for the outcome.
* ``POST /teams/{team_id}/members/{user_id}/resend``: "Resend invite" (the leader or an event
  manager), at most ``team_repo_resends_per_day`` per member per day.

Every action is audited. See ``pathcreators/team_repos``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from pathcreators.db.session import Database, get_database
from pathcreators.integrations.github import GitHubDep, GitHubSettings
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.security.auth.dependencies import CurrentUser, Db
from pathcreators.settings import get_settings
from pathcreators.team_repos import service
from pathcreators.team_repos.schemas import CreateRepositoryIn, TeamRepositoryOut
from pathcreators.team_repos.service import TeamRepoError
from pathcreators.team_repos.settings import TeamRepoSettings

router = APIRouter(prefix="/api/team-repository", tags=["team-repository"])

DatabaseDep = Annotated[Database, Depends(get_database)]


def _fail(exc: TeamRepoError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


async def _out(db: Db, team_id: uuid.UUID, user: CurrentUser) -> TeamRepositoryOut:
    db.expire_all()
    try:
        return await service.overview(db, team_id, user, settings=get_settings(TeamRepoSettings))
    except TeamRepoError as exc:
        raise _fail(exc) from None


@router.get("/teams/{team_id}")
async def get_repository(team_id: uuid.UUID, db: Db, user: CurrentUser) -> TeamRepositoryOut:
    return await _out(db, team_id, user)


@router.post("/teams/{team_id}")
async def create_repository(
    team_id: uuid.UUID, body: CreateRepositoryIn, db: Db, user: CurrentUser
) -> TeamRepositoryOut:
    if not get_settings(OrchestratorSettings).orchestrator_requests_enabled:
        raise _fail(
            TeamRepoError(
                "requests_off",
                "Repositories can't be created on this server right now. Ask your event manager.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        )
    try:
        await service.request_creation(
            db,
            team_id,
            user,
            body.name,
            template=get_settings(GitHubSettings).github_template_repo,
        )
    except TeamRepoError as exc:
        raise _fail(exc) from None
    return await _out(db, team_id, user)


@router.post("/teams/{team_id}/members/{user_id}/resend")
async def resend_invite(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Db,
    database: DatabaseDep,
    github: GitHubDep,
    user: CurrentUser,
) -> TeamRepositoryOut:
    try:
        await service.resend(
            database, github, team_id, user_id, user, settings=get_settings(TeamRepoSettings)
        )
    except TeamRepoError as exc:
        raise _fail(exc) from None
    return await _out(db, team_id, user)


__all__ = ["router"]
