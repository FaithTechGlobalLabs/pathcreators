"""The builder's own view of the team repository, for Creator (INS-06, INS-10).

Creator signs in with a builder token, not a web session, so it reaches the repository
through ``TokenHolder``: the token's owner, as a member of the token's team, with no event
roles. ``mine`` is the team page's overview cut down to that member; ``resend_mine`` asks
GitHub for a fresh invitation for them under the same daily limit as the team page.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.integrations.github import GitHubClient
from pathcreators.team_repos import service
from pathcreators.team_repos.schemas import (
    CreatorInviteOut,
    CreatorRepositoryLinksOut,
    CreatorRepositoryOut,
)
from pathcreators.team_repos.service import TeamRepoError, TokenHolder
from pathcreators.team_repos.settings import TeamRepoSettings


async def mine(
    db: AsyncSession,
    team_id: uuid.UUID,
    holder: TokenHolder,
    *,
    settings: TeamRepoSettings,
) -> CreatorRepositoryOut:
    view = await service.overview(db, team_id, holder, settings=settings)
    me = next((m for m in view.members if m.user_id == holder.user_id), None)
    if me is None:  # pragma: no cover - overview refuses non-members first
        raise TeamRepoError("not_found", "We can't find that team.", 404)
    links = None
    repo = view.repository
    if repo is not None and repo.url and repo.full_name:
        url = repo.url.rstrip("/")
        links = CreatorRepositoryLinksOut(
            name=repo.name,
            full_name=repo.full_name,
            url=url,
            clone_url=f"{url}.git",
            invitation_url=f"{url}/invitations",
        )
    return CreatorRepositoryOut(
        team_id=view.team_id,
        stage=view.stage,
        repository=links,
        invite=CreatorInviteOut(
            status=me.status,
            github_login=me.github_login,
            accepted_login=me.accepted_login,
            can_resend=me.can_resend,
            resends_per_day=view.resends_per_day,
        ),
    )


async def resend_mine(
    database: Database,
    github: GitHubClient,
    team_id: uuid.UUID,
    holder: TokenHolder,
    *,
    settings: TeamRepoSettings,
) -> None:
    await service.resend(database, github, team_id, holder.user_id, holder, settings=settings)
