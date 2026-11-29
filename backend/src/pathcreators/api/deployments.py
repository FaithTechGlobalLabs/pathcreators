"""/api/deployments: deploy status for the team page (GIT-07, HOST-02, E07.S4).

* ``POST /report``: the team repo's workflow reports a deploy ``started``, ``succeeded`` or
  ``failed`` (``deploy/report.sh`` in the template). Authenticated by the run's GitHub Actions
  OIDC token (``Authorization: Bearer``), verified against GitHub's keys: no session, no CSRF,
  no stored secret (ADR-014). 401 for a bad token, 403 for a repository that isn't a team's,
  503 when GitHub's keys can't be fetched. Not in the OpenAPI document (it isn't for the web
  app).
* ``GET /teams/{team_id}``: the team's web address, whether it is live, and its recent
  deploys. Members, the event's managers and admins; anyone else gets 404.

See ``pathcreators/deployments``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status

from pathcreators.deployments import service
from pathcreators.deployments.oidc import KeysUnavailableError, TokenError, get_verifier
from pathcreators.deployments.schemas import DeployReportIn, DeployReportOut, TeamDeploymentsOut
from pathcreators.deployments.service import DeployReportError
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.integrations.github import GitHubSettings
from pathcreators.security.auth.dependencies import CurrentUser, Db
from pathcreators.settings import get_settings
from pathcreators.team_repos.service import TeamRepoError

router = APIRouter(prefix="/api/deployments", tags=["deployments"])

BEARER = "bearer "


def _problem(code: str, message: str, status_code: int) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


@router.post("/report", include_in_schema=False, status_code=status.HTTP_202_ACCEPTED)
async def report(
    body: DeployReportIn,
    db: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> DeployReportOut:
    if not authorization or not authorization.lower().startswith(BEARER):
        raise _problem(
            "missing_token",
            "Send the run's GitHub Actions identity token as 'Authorization: Bearer <token>'.",
            status.HTTP_401_UNAUTHORIZED,
        )
    settings = get_settings(DeploymentSettings)
    try:
        run = await get_verifier(settings).verify(authorization[len(BEARER) :].strip())
    except TokenError as exc:
        raise _problem("invalid_token", exc.message, status.HTTP_401_UNAUTHORIZED) from None
    except KeysUnavailableError:
        raise _problem(
            "keys_unavailable",
            "PathCreators couldn't check the token with GitHub just now. Try again shortly.",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from None
    try:
        row = await service.record_report(
            db,
            run,
            body.status,
            body.message,
            settings=settings,
            org=get_settings(GitHubSettings).github_org,
        )
    except DeployReportError as exc:
        raise _problem(exc.code, exc.message, exc.status) from None
    return DeployReportOut(deployment_id=row.id, status=row.status)


@router.get("/teams/{team_id}")
async def team_deployments(team_id: uuid.UUID, db: Db, user: CurrentUser) -> TeamDeploymentsOut:
    try:
        return await service.team_deployments(
            db, team_id, user, settings=get_settings(DeploymentSettings)
        )
    except TeamRepoError as exc:
        raise _problem(exc.code, exc.message, exc.status) from None


__all__ = ["router"]
