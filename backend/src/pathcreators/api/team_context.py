"""/api/team-context: a team's recent app logs and failed deploy output, for the team page
(E10.S2: HOST-05, GIT-09).

* ``GET /teams/{team_id}``: the app address, the latest deploy (with the end of its log when
  it failed), and the app's recent logs and pod states. Members, the event's managers and
  admins; anyone else gets the same 404 as for a team that doesn't exist
  (``team_repos.service.access``).

Logs and build output are bounded and scrubbed of secrets before they are stored; see
``pathcreators/team_context``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request
from redis.asyncio import Redis

from pathcreators.db.session import get_database
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.security.auth.dependencies import CurrentUser, Db
from pathcreators.settings import Settings, get_settings
from pathcreators.team_context.service import TeamContext, TeamDiagnosticsOut
from pathcreators.team_context.snapshots import (
    MemorySnapshotStore,
    RedisSnapshotStore,
    SnapshotStore,
)
from pathcreators.team_repos.service import TeamRepoError, access

router = APIRouter(prefix="/api/team-context", tags=["team-context"])


def snapshot_store(request: Request) -> SnapshotStore:
    """The process's store of readings (``app.state.team_context_store``; tests set their own)."""
    store: SnapshotStore | None = getattr(request.app.state, "team_context_store", None)
    if store is None:
        url = get_settings(Settings).redis_url
        store = (
            RedisSnapshotStore(
                Redis.from_url(url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2)
            )
            if url is not None
            else MemorySnapshotStore()
        )
        request.app.state.team_context_store = store
    return store


@router.get("/teams/{team_id}")
async def team_diagnostics(
    team_id: uuid.UUID, request: Request, db: Db, user: CurrentUser
) -> TeamDiagnosticsOut:
    try:
        await access(db, team_id, user)
    except TeamRepoError as exc:
        raise HTTPException(
            status_code=exc.status, detail={"code": exc.code, "message": exc.message}
        ) from None
    context = TeamContext(
        get_database(request).session,
        snapshot_store(request),
        deployments=get_settings(DeploymentSettings),
    )
    return await context.diagnostics(team_id, user)


__all__ = ["router"]
