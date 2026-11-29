"""/api/creator/deploys: the builder's team's deploys, for Creator (E10.S4, CRT-03, CRT-04).

* ``GET /api/creator/deploys`` (``Authorization: Bearer <builder token>``, no cookies): the
  app's address, whether it is live, the latest deploy and the recent ones (commit, status,
  message, log link): the team page's view (``TeamDeploymentsOut``). ``creator deploy-status``
  reads it, and ``--wait`` follows the deploy of a pushed commit until it is live or failed.
  Not cached: it is read every few seconds only while a deploy is being followed.

The feature lives in ``pathcreators/creator_deploys``.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from pathcreators.api.creator_repository import NO_STORE, Builder
from pathcreators.creator_deploys.service import builder_deployments
from pathcreators.deployments.schemas import TeamDeploymentsOut
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.security.auth.dependencies import Db
from pathcreators.settings import get_settings
from pathcreators.team_repos.service import TeamRepoError

router = APIRouter(prefix="/api/creator/deploys", tags=["creator"])


@router.get(
    "",
    summary="Your team's app address and deploys, for Creator (builder token)",
    responses={401: {"description": "No valid builder token"}},
)
async def my_deploys(db: Db, who: Builder, response: Response) -> TeamDeploymentsOut:
    response.headers.update(NO_STORE)
    try:
        return await builder_deployments(
            db,
            team_id=who.team_id,
            user_id=who.holder.user_id,
            settings=get_settings(DeploymentSettings),
        )
    except TeamRepoError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": exc.message},
            headers=NO_STORE,
        ) from None


__all__ = ["router"]
