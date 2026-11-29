"""/api/team-readiness: your readiness checklist on the team page (E11.S1, TBX-01, TBX-05).

* ``GET /teams/{team_id}``: each item (intake, GitHub username, repository, your GitHub
  invitation, Creator sign-in, first deploy) with a status and a reason, the team's hosting
  space state, and the next step. Builders get all six items; participants get intake,
  repository and first deploy.

Members of the team only; anyone else gets 404, as if the team didn't exist. The page polls it,
so it is read-only and cheap. The feature lives in ``pathcreators.team_readiness``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Response

from pathcreators.security.auth.dependencies import CurrentUser, Db, problem
from pathcreators.team_readiness import service
from pathcreators.team_readiness.schemas import TeamReadinessOut
from pathcreators.team_repos.service import TeamRepoError

router = APIRouter(prefix="/api/team-readiness", tags=["team-readiness"])


def utcnow() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/teams/{team_id}",
    response_model=TeamReadinessOut,
    summary="Your readiness checklist for this team, and your next step",
    responses={404: {"description": "No such team, or you're not on it"}},
)
async def team_readiness(
    team_id: uuid.UUID, user: CurrentUser, db: Db, response: Response
) -> TeamReadinessOut:
    try:
        out = await service.readiness(db, team_id, user, now=utcnow())
    except (service.ReadinessError, TeamRepoError) as exc:
        raise problem(exc.status, exc.code, exc.message) from None
    response.headers["Cache-Control"] = "no-store"
    return out


__all__ = ["router"]
