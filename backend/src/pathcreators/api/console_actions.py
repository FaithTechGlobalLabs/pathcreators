"""/api/console-actions: what the event console needs beyond the APIs it reuses (E12.S2,
OPS-02, OPS-03, NFR-12).

The console's action bar calls each feature's own API (approve and reject, provision and
retry, suspend and restore, close early and extend, resend invites). These are the few that
had no API a manager could use:

* ``GET  /teams/{team_id}/quota``: the team's AI quota as stored, and its usage.
* ``PUT  /teams/{team_id}/quota``: change it (any of budget, tokens, requests, rate, burst,
  requests at once; optional reason). Audited ``quota.changed`` as the manager.
* ``POST /teams/{team_id}/repository``: ask for the team's repository on its behalf.
  Audited ``team_repository.requested`` (``on_behalf``) as the manager.
* ``GET  /audit``: the audit log for the console, newest first, filtered by ``event_id``,
  ``team_id``, ``actor``, ``action``, ``since`` and ``until``; ``before`` + ``limit`` page it.
* ``GET  /audit/facets``: who acted and which actions happened (for the filter lists).

Team routes: admins and managers of the team's event; anyone else gets the same 404 as for a
team that doesn't exist. Audit routes: admins see everything, managers their events' entries
(``console_actions/audit_view.py``). Errors answer ``{"detail": {"code", "message"}}``, with
``fields`` when particular inputs need attention.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime

from pathcreators.console_actions import audit_view, quota
from pathcreators.console_actions.audit_view import (
    AuditFacetsOut,
    AuditFilters,
    ConsoleAuditPageOut,
)
from pathcreators.console_actions.errors import ConsoleActionError
from pathcreators.domain import audit
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.github import GitHubSettings
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.security.auth.dependencies import CurrentUser, Db
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings
from pathcreators.team_repos import service as team_repos
from pathcreators.team_repos.schemas import CreateRepositoryIn, TeamRepositoryOut
from pathcreators.team_repos.service import TeamRepoError
from pathcreators.team_repos.settings import TeamRepoSettings

router = APIRouter(prefix="/api/console-actions", tags=["console-actions"])

NO_STORE = {"Cache-Control": "no-store"}
Limit = Annotated[int, Query(ge=1, le=200, description="Entries per page")]


def _fail(error: ConsoleActionError | TeamRepoError) -> HTTPException:
    detail: dict[str, object] = {"code": error.code, "message": error.message}
    if isinstance(error, ConsoleActionError) and error.fields:
        detail["fields"] = error.fields
    return HTTPException(status_code=error.status, detail=detail)


async def _team_as_manager(db: Db, team_id: uuid.UUID, user: Principal) -> Team:
    team = await db.get(Team, team_id)
    if team is None or not await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        # Same answer for "no such team" and "not yours", so ids reveal nothing.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "We can't find that team."},
        )
    return team


# --- quota -----------------------------------------------------------------------------------


@router.get(
    "/teams/{team_id}/quota",
    summary="A team's AI quota and usage (event managers)",
    response_model=quota.TeamQuotaOut,
)
async def read_team_quota(team_id: uuid.UUID, db: Db, user: CurrentUser) -> JSONResponse:
    team = await _team_as_manager(db, team_id, user)
    out = await quota.read_quota(db, team)
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)


@router.put(
    "/teams/{team_id}/quota",
    summary="Change a team's AI quota (event managers). Audited",
    response_model=quota.TeamQuotaChangeOut,
)
async def set_team_quota(
    team_id: uuid.UUID, body: quota.TeamQuotaIn, db: Db, user: CurrentUser
) -> quota.TeamQuotaChangeOut:
    team = await _team_as_manager(db, team_id, user)
    try:
        out = await quota.set_quota(db, team, body, actor=audit.Actor.user(user.user_id))
    except ConsoleActionError as error:
        raise _fail(error) from None
    await db.commit()
    return out


# --- repository on the team's behalf ---------------------------------------------------------


@router.post(
    "/teams/{team_id}/repository",
    summary="Create the team's repository on its behalf (event managers). Audited",
    response_model=TeamRepositoryOut,
)
async def create_repository_for_team(
    team_id: uuid.UUID, body: CreateRepositoryIn, db: Db, user: CurrentUser
) -> TeamRepositoryOut:
    await _team_as_manager(db, team_id, user)
    if not get_settings(OrchestratorSettings).orchestrator_requests_enabled:
        raise _fail(
            TeamRepoError(
                "requests_off",
                "Repositories can't be created on this server right now. Ask a FaithTech admin.",
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        )
    try:
        await team_repos.request_creation(
            db,
            team_id,
            user,
            body.name,
            template=get_settings(GitHubSettings).github_template_repo,
            on_behalf=user.user_id,
        )
        db.expire_all()
        return await team_repos.overview(db, team_id, user, settings=get_settings(TeamRepoSettings))
    except TeamRepoError as error:
        raise _fail(error) from None


# --- audit log viewer ------------------------------------------------------------------------


@router.get(
    "/audit",
    summary="The audit log for the console, newest first (managers: their events; admins: all)",
    response_model=ConsoleAuditPageOut,
)
async def read_audit(
    db: Db,
    user: CurrentUser,
    event_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
    actor: Annotated[
        str | None,
        Query(max_length=80, description="`user:<id>` or `system:<name>`, from the facets"),
    ] = None,
    action: Annotated[str | None, Query(max_length=64)] = None,
    since: Annotated[AwareDatetime | None, Query(description="From this time (inclusive)")] = None,
    until: Annotated[AwareDatetime | None, Query(description="Up to this time (exclusive)")] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Limit = 50,
) -> JSONResponse:
    try:
        scope = audit_view.scope_of(user)
        filters = AuditFilters(
            event_id=event_id,
            team_id=team_id,
            actor=audit_view.parse_actor(actor) if actor else None,
            action=action or None,
            since=since,
            until=until,
        )
        page = await audit_view.read_page(db, scope, filters, before=before, limit=limit)
    except ConsoleActionError as error:
        raise _fail(error) from None
    return JSONResponse(page.model_dump(mode="json"), headers=NO_STORE)


@router.get(
    "/audit/facets",
    summary="Who acted and which actions happened, for the audit log's filters",
    response_model=AuditFacetsOut,
)
async def read_audit_facets(
    db: Db, user: CurrentUser, event_id: uuid.UUID | None = None
) -> JSONResponse:
    try:
        facets = await audit_view.read_facets(db, audit_view.scope_of(user), event_id=event_id)
    except ConsoleActionError as error:
        raise _fail(error) from None
    return JSONResponse(facets.model_dump(mode="json"), headers=NO_STORE)
