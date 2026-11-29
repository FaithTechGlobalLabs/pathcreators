"""The team context a help request carries (TBX-04): a snapshot taken when it is made.

What the manager needs to start helping without asking: the team (status, size, builders),
the event (where it is in its AI window), the team's hosting space and database (state, which
part failed), its repository (stage, name) and its app (deployed or not, its address).

Error texts come from the platform's own reconcilers, are already shown on the console, and
still go through ``scrub`` and a length cap. Nobody's name or address is included: the request
row already says who asked.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.events.service import status_of
from pathcreators.domain.teams.models import Membership, Team
from pathcreators.help.redaction import scrub
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from pathcreators.team_repos.models import TeamRepository
from pathcreators.team_repos.service import stage_of

ERROR_MAX = 300


def _error(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = scrub(text).text
    return cleaned if len(cleaned) <= ERROR_MAX else cleaned[: ERROR_MAX - 1] + "…"


async def team_context(db: AsyncSession, team: Team, event: Event, now: datetime) -> dict[str, Any]:
    members, builders = (
        await db.execute(
            select(
                func.count(Membership.id),
                func.count(Membership.id).filter(Membership.is_builder.is_(True)),
            ).where(Membership.team_id == team.id)
        )
    ).one()
    env = await db.scalar(select(TeamEnvironment).where(TeamEnvironment.team_id == team.id))
    parts: dict[str, TeamEnvironmentPart] = {}
    if env is not None:
        rows = await db.scalars(
            select(TeamEnvironmentPart).where(TeamEnvironmentPart.environment_id == env.id)
        )
        parts = {p.part: p for p in rows}
    repo = await db.scalar(select(TeamRepository).where(TeamRepository.team_id == team.id))

    return {
        "captured_at": now.isoformat(),
        "team": {
            "id": str(team.id),
            "name": team.name,
            "status": team.status,
            "members": int(members),
            "builders": int(builders),
        },
        "event": {
            "id": str(event.id),
            "name": event.name,
            "status": status_of(event, now).value,
            "timezone": event.timezone,
            "window_opens_at": event.window_opens_at.isoformat(),
            "window_closes_at": event.window_closes_at.isoformat(),
        },
        "environment": None
        if env is None
        else {
            "state": env.state,
            "last_error": _error(env.last_error),
            "parts": [
                {"part": p.part, "state": p.state, "attempts": p.attempts}
                for p in sorted(parts.values(), key=lambda p: p.part)
            ],
            "database_size_state": env.database_size_state,
        },
        "repository": {
            "stage": stage_of(team, env, parts),
            "full_name": repo.full_name if repo else None,
            "url": repo.html_url if repo else None,
            "last_error": _error(repo.last_error) if repo else None,
        },
        "app": {
            "deployed": bool(env and env.app_url),
            "url": env.app_url if env else None,
        },
    }
