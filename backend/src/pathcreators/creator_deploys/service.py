"""A builder token's view of its team's deploys (E10.S4).

It is the team page's view (``deployments.service.team_deployments``) asked as the token's
owner: ``team_repos.service.access`` lets a team's members see it, and a token carries no
event roles (``TokenHolder``), so it reaches only its own team.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.deployments import service as deployments
from pathcreators.deployments.schemas import TeamDeploymentsOut
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.security.auth.roles import Principal
from pathcreators.team_repos.service import TokenHolder


async def builder_deployments(
    db: AsyncSession,
    *,
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    settings: DeploymentSettings,
    now: datetime | None = None,
) -> TeamDeploymentsOut:
    """The team's address, live deploy, latest deploy and recent deploys, newest first.

    Raises ``team_repos.service.TeamRepoError`` (404) when the user is no longer on the team.
    """
    # team_deployments checks access with team_repos.service.access, which takes any
    # Requester (a web session's Principal or a builder token's TokenHolder); its annotation
    # names only Principal.
    holder = cast(Principal, TokenHolder(user_id))
    return await deployments.team_deployments(db, team_id, holder, settings=settings, now=now)
