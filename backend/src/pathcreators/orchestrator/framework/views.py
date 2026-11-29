"""What the console reads about team environments (OPS-01 "provisioning status per part")."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.orchestrator.framework.service import provisioning_lead, scheduled_for
from pathcreators.orchestrator.state.machine import STATE_LABELS, EnvState, PartState
from pathcreators.orchestrator.state.models import (
    DatabaseSizeState,
    TeamEnvironment,
    TeamEnvironmentPart,
)

PART_TITLES = {"namespace": "Hosting space", "database": "Database", "repository": "Repository"}
SAFE_DETAIL_KEYS = frozenset(
    {
        "namespace",
        "objects",
        "deploy_service_account",
        "pruned",
        "database",
        "role",
        "host",
        "secret",
        "tls",
        "reprovision_requested",
        "teardown",
        "teardown_failed",
        "repository",
        "url",
        "wired",
        "invited",
        "pending",
        "accepted",
        "not_invited",
    }
)


class PartOut(BaseModel):
    part: str
    title: str
    state: PartState
    attempts: int
    next_attempt_at: datetime | None
    last_attempt_at: datetime | None
    succeeded_at: datetime | None
    last_error: str | None
    details: dict[str, Any]


class DatabaseSizeOut(BaseModel):
    state: DatabaseSizeState
    bytes: int | None
    limit_mb: int
    checked_at: datetime | None
    cleanup_until: datetime | None
    maintenance_pending: str | None
    """A maintenance action waiting for the worker (cleanup, compact, end, check)."""
    maintenance_error: str | None
    """Why the last maintenance action failed, if it did."""


class TeamEnvironmentOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    event_id: uuid.UUID
    state: EnvState
    state_label: str
    namespace: str
    database_name: str
    db_secret_ref: str | None
    repo_url: str | None = None
    """The team's repository on GitHub, once created (E07.S2)."""
    last_error: str | None
    updated_at: datetime
    scheduled_for: datetime | None = None
    """Approved before the provisioning lead time: when provisioning starts (window opening
    minus E13.S3's ``spend_provisioning_lead_hours``). None once it may start."""
    parts: list[PartOut]
    database_size: DatabaseSizeOut


class WaitingTeamOut(BaseModel):
    team_id: uuid.UUID
    team_name: str


class TeamEnvironmentsOut(BaseModel):
    event_id: uuid.UUID
    provisioning_enabled: bool
    """False when this deployment doesn't take provisioning requests: status is shown, actions
    are off. (Requests are carried out by the worker.)"""
    environments: list[TeamEnvironmentOut]
    approved_without_environment: list[WaitingTeamOut]
    """Approved teams the orchestrator hasn't picked up yet."""


def environment_out(
    env: TeamEnvironment,
    team_name: str,
    parts: list[TeamEnvironmentPart],
    *,
    default_limit_mb: int,
    order: list[str] | None = None,
    scheduled_for: datetime | None = None,
) -> TeamEnvironmentOut:
    rank = {p: i for i, p in enumerate(order or [])}
    rows = sorted(parts, key=lambda p: (rank.get(p.part, len(rank)), p.part))
    return TeamEnvironmentOut(
        team_id=env.team_id,
        team_name=team_name,
        event_id=env.event_id,
        state=EnvState(env.state),
        state_label=STATE_LABELS[EnvState(env.state)],
        namespace=env.namespace,
        database_name=env.database_name,
        db_secret_ref=env.db_secret_ref,
        repo_url=env.repo_url,
        last_error=env.last_error,
        updated_at=env.updated_at,
        scheduled_for=scheduled_for,
        parts=[
            PartOut(
                part=p.part,
                title=PART_TITLES.get(p.part, p.part.replace("_", " ").capitalize()),
                state=PartState(p.state),
                attempts=p.attempts,
                next_attempt_at=p.next_attempt_at,
                last_attempt_at=p.last_attempt_at,
                succeeded_at=p.succeeded_at,
                last_error=p.last_error,
                details={k: v for k, v in (p.details or {}).items() if k in SAFE_DETAIL_KEYS},
            )
            for p in rows
        ],
        database_size=DatabaseSizeOut(
            state=DatabaseSizeState(env.database_size_state),
            bytes=env.database_size_bytes,
            limit_mb=env.database_size_limit_mb or default_limit_mb,
            checked_at=env.database_size_checked_at,
            cleanup_until=env.database_cleanup_until,
            maintenance_pending=env.database_maintenance_action,
            maintenance_error=env.database_maintenance_error,
        ),
    )


async def environments_of_event(
    session: AsyncSession,
    event_id: uuid.UUID,
    *,
    default_limit_mb: int,
    order: list[str],
    lead: timedelta | None = None,
    now: datetime | None = None,
) -> tuple[list[TeamEnvironmentOut], list[WaitingTeamOut]]:
    lead = lead if lead is not None else provisioning_lead()
    now = now or datetime.now(UTC)
    event = await session.get(Event, event_id)
    rows = (
        await session.execute(
            select(TeamEnvironment, Team.name)
            .join(Team, Team.id == TeamEnvironment.team_id)
            .where(TeamEnvironment.event_id == event_id)
            .order_by(Team.name)
        )
    ).all()
    env_ids = [env.id for env, _ in rows]
    parts: dict[uuid.UUID, list[TeamEnvironmentPart]] = {i: [] for i in env_ids}
    if env_ids:
        for p in (
            await session.scalars(
                select(TeamEnvironmentPart).where(TeamEnvironmentPart.environment_id.in_(env_ids))
            )
        ).all():
            parts[p.environment_id].append(p)
    out = [
        environment_out(
            env,
            name,
            parts[env.id],
            default_limit_mb=default_limit_mb,
            order=order,
            scheduled_for=scheduled_for(env, event, lead, now) if event else None,
        )
        for env, name in rows
    ]
    missing = (
        await session.execute(
            select(Team.id, Team.name)
            .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
            .where(Team.event_id == event_id, Team.status == "approved")
            .where(TeamEnvironment.id.is_(None))
            .order_by(Team.name)
        )
    ).all()
    return out, [WaitingTeamOut(team_id=i, team_name=n) for i, n in missing]
