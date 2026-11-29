"""The read side: one team's environment as the MCP tools and the team page show it.

Every method takes the team id **from the caller's identity**, never from what is asked: the
MCP tools pass the access grant's team and builder (the builder token's own), the API passes a
team the signed-in member was checked against (``team_repos.service.access``). Nothing here
accepts a team, namespace, repository or run from a request.

Deploys are the one shared view (``TeamDeploymentsOut``): for a builder token it comes from
``creator_deploys.service.builder_deployments`` (what ``creator deploy-status`` and the status
line read, E10.S4), for the team page from ``deployments.service.team_deployments``, the same
function underneath. So Claude, Creator and the page always agree, state for state and on the
live commit. Logs and a failed deploy's output come from the latest reading
(``snapshots.py``), taken by the worker at most ``team_context_collect_seconds`` ago.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.creator_deploys.service import builder_deployments
from pathcreators.deployments.schemas import TeamDeploymentsOut
from pathcreators.deployments.service import team_deployments
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.security.auth.roles import Principal
from pathcreators.team_context.profile import TeamProfile, team_profile
from pathcreators.team_context.snapshots import (
    BuildOutput,
    LogBlock,
    PodStatus,
    SnapshotStore,
    TeamSnapshot,
)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
Who = uuid.UUID | Principal
"""A builder token's user id (the MCP tools), or a signed-in web user (the team page)."""


class LogsOut(BaseModel):
    collected_at: datetime | None
    """When the logs were read (``None``: no reading yet)."""
    pods: list[PodStatus] = Field(default_factory=list)
    logs: list[LogBlock] = Field(default_factory=list)
    error: str | None = None


class DeployStatusOut(TeamDeploymentsOut):
    """The shared deploy view, plus a failed deploy's output."""

    live_sha: str | None = None
    """Short commit id the address serves (the latest deploy that succeeded), as the status
    line shows it; ``None`` when nothing has gone live yet, even if a deploy failed."""
    build: BuildOutput | None = None
    """The end of the latest deploy's log, when it failed."""
    build_pending: bool = False
    """The latest deploy failed and its log hasn't been fetched yet (within a minute)."""
    build_error: str | None = None


class TeamDiagnosticsOut(DeployStatusOut):
    """What the team page's "App logs and errors" section shows (HOST-05, GIT-09)."""

    app_logs: LogsOut


class TeamContext:
    def __init__(
        self,
        sessions: SessionFactory,
        store: SnapshotStore,
        *,
        deployments: DeploymentSettings | None = None,
    ) -> None:
        self.sessions = sessions
        self.store = store
        self.deployments = deployments or DeploymentSettings()

    async def profile(self, team_id: uuid.UUID) -> TeamProfile | None:
        async with self.sessions() as db:
            return await team_profile(db, team_id)

    async def deploys(self, team_id: uuid.UUID, who: Who) -> TeamDeploymentsOut:
        """The shared deploy view. Raises ``TeamRepoError`` (404) for someone not on the team."""
        async with self.sessions() as db:
            if isinstance(who, uuid.UUID):
                return await builder_deployments(
                    db, team_id=team_id, user_id=who, settings=self.deployments
                )
            return await team_deployments(db, team_id, who, settings=self.deployments)

    async def snapshot(self, team_id: uuid.UUID) -> TeamSnapshot | None:
        snap = await self.store.get(team_id)
        # Belt and braces: a reading is only ever shown for the team it was taken for.
        return snap if snap is not None and snap.team_id == team_id else None

    async def deploy_status(
        self, team_id: uuid.UUID, who: Who, snap: TeamSnapshot | None = None
    ) -> DeployStatusOut:
        view = await self.deploys(team_id, who)
        out = DeployStatusOut(
            **view.model_dump(), live_sha=view.live.short_sha if view.live else None
        )
        if view.latest is None or view.latest.status != "failed":
            return out
        snap = snap or await self.snapshot(team_id)
        build = snap.build if snap is not None else None
        if build is not None and build.deployment_id == view.latest.id:
            out.build = build
        elif snap is not None and snap.build_error:
            out.build_error = snap.build_error
        else:
            out.build_pending = True
        return out

    async def logs(self, team_id: uuid.UUID, snap: TeamSnapshot | None = None) -> LogsOut:
        snap = snap or await self.snapshot(team_id)
        if snap is None:
            return LogsOut(collected_at=None)
        return LogsOut(
            collected_at=snap.collected_at, pods=snap.pods, logs=snap.logs, error=snap.logs_error
        )

    async def diagnostics(self, team_id: uuid.UUID, who: Who) -> TeamDiagnosticsOut:
        snap = await self.snapshot(team_id)
        status = await self.deploy_status(team_id, who, snap)
        return TeamDiagnosticsOut(**status.model_dump(), app_logs=await self.logs(team_id, snap))
