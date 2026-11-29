"""/api/team-environments: each team's hosting space and database, for event managers
(PROV-01 … PROV-03, OPS-01, OPS-02).

* ``GET  /events/{event_id}``: every team's environment state and each part's status.
* ``POST /teams/{team_id}/provision``: start provisioning an approved team (idempotent).
* ``POST /teams/{team_id}/retry``: queue failed parts again (optionally one part).
* ``POST /teams/{team_id}/parts/{part}/reprovision``: run one part again from the start.
* ``POST /teams/{team_id}/database/maintenance``: cleanup window, compact, end, check.

Event managers of the team's event and admins only; every action is audited. The API holds
no cluster or teams-database credentials: actions are recorded (``orchestrator.framework.
service``) and the worker's orchestrator carries them out, so the answer shows the request
queued, and the console polls for the outcome. In local development the orchestrator may
run in this process (``orchestrator_lifespan``), which then picks requests up at once.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.teams_database import TeamsDatabaseSettings
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.lifespan import orchestrator_lifespan
from pathcreators.orchestrator.framework.reconciler import registered_parts
from pathcreators.orchestrator.framework.service import EnvironmentRequestError
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.framework.views import (
    TeamEnvironmentOut,
    TeamEnvironmentsOut,
    environment_out,
    environments_of_event,
)
from pathcreators.orchestrator.state.models import TeamEnvironmentPart
from pathcreators.security.auth.dependencies import CurrentUser, Db, require_event_role
from pathcreators.security.auth.roles import Principal
from pathcreators.settings import get_settings

router = APIRouter(
    prefix="/api/team-environments", tags=["team-environments"], lifespan=orchestrator_lifespan
)


def _problem(code: str, message: str, status_code: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _settings() -> OrchestratorSettings:
    return get_settings(OrchestratorSettings)


def _require_requests() -> None:
    if not _settings().orchestrator_requests_enabled:
        raise _problem(
            "provisioning_off",
            "Provisioning isn't running on this server, so nothing can be started or retried"
            " here. Ask a FaithTech admin.",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )


def _default_limit() -> int:
    return get_settings(TeamsDatabaseSettings).teams_database_size_limit_mb


async def _team_as_manager(db: Db, team_id: uuid.UUID, user: Principal) -> Team:
    team = await db.get(Team, team_id)
    if team is None or not await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER):
        # Same answer for "no such team" and "not yours", so ids reveal nothing.
        raise _problem("not_found", "We can't find that team.", status.HTTP_404_NOT_FOUND)
    return team


async def _out(db: Db, team: Team) -> TeamEnvironmentOut:
    env = await service.environment_of(db, team.id)
    if env is None:
        raise _problem("no_environment", "This team has no environment yet.", 404)
    parts = (
        await db.scalars(
            select(TeamEnvironmentPart)
            .where(TeamEnvironmentPart.environment_id == env.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    event = await db.get(Event, team.event_id)
    return environment_out(
        env,
        team.name,
        list(parts),
        default_limit_mb=_default_limit(),
        order=registered_parts(),
        scheduled_for=service.scheduled_for(
            env, event, service.provisioning_lead(), datetime.now(UTC)
        )
        if event is not None
        else None,
    )


def _fail(exc: EnvironmentRequestError) -> HTTPException:
    return _problem(exc.code, exc.message, exc.status)


@router.get(
    "/events/{event_id}",
    dependencies=[Depends(require_event_role(Role.EVENT_MANAGER))],
)
async def list_environments(event_id: uuid.UUID, db: Db) -> TeamEnvironmentsOut:
    envs, missing = await environments_of_event(
        db,
        event_id,
        default_limit_mb=_default_limit(),
        order=registered_parts(),
    )
    return TeamEnvironmentsOut(
        event_id=event_id,
        provisioning_enabled=_settings().orchestrator_requests_enabled,
        environments=envs,
        approved_without_environment=missing,
    )


@router.post("/teams/{team_id}/provision")
async def provision(team_id: uuid.UUID, db: Db, user: CurrentUser) -> TeamEnvironmentOut:
    team = await _team_as_manager(db, team_id, user)
    _require_requests()
    try:
        await service.request_provisioning(
            db, team.id, settings=_settings(), actor=audit.Actor.user(user.user_id)
        )
    except EnvironmentRequestError as exc:
        raise _fail(exc) from None
    return await _out(db, team)


class RetryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    part: str | None = None
    """Retry just this part; all failed parts when left out."""


@router.post("/teams/{team_id}/retry")
async def retry(
    team_id: uuid.UUID,
    db: Db,
    user: CurrentUser,
    body: Annotated[RetryIn | None, Body()] = None,
) -> TeamEnvironmentOut:
    team = await _team_as_manager(db, team_id, user)
    _require_requests()
    try:
        await service.retry(
            db, team.id, actor=audit.Actor.user(user.user_id), part=body.part if body else None
        )
    except EnvironmentRequestError as exc:
        raise _fail(exc) from None
    return await _out(db, team)


@router.post("/teams/{team_id}/parts/{part}/reprovision")
async def reprovision(
    team_id: uuid.UUID, part: str, db: Db, user: CurrentUser
) -> TeamEnvironmentOut:
    team = await _team_as_manager(db, team_id, user)
    _require_requests()
    try:
        await service.reprovision(db, team.id, part, actor=audit.Actor.user(user.user_id))
    except EnvironmentRequestError as exc:
        raise _fail(exc) from None
    return await _out(db, team)


class MaintenanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["cleanup", "compact", "end", "check"]


@router.post("/teams/{team_id}/database/maintenance")
async def database_maintenance(
    team_id: uuid.UUID, body: MaintenanceIn, db: Db, user: CurrentUser
) -> TeamEnvironmentOut:
    """Queued for the worker (``compact`` may take minutes); the answer shows it pending."""
    team = await _team_as_manager(db, team_id, user)
    _require_requests()
    try:
        await service.request_maintenance(
            db, team.id, body.action, actor=audit.Actor.user(user.user_id)
        )
    except EnvironmentRequestError as exc:
        raise _fail(exc) from None
    return await _out(db, team)


__all__ = ["router"]
