"""``home``: what the signed-in home dashboard shows, cheaply (X-10).

Each section reads through the features that own the data, in a fixed number of statements:

* **your team**: ``domain.teams.mine.my_teams`` (one statement: every team with its event, your
  membership, intake and Creator sign-in), then one statement for the current team's AI quota,
  environment and latest deploy, plus the spend-cap maths the gateway enforces
  (``spend.costs.max_ai_budgets_micros``) once the team has a quota;
* **your events** (managers and admins): ``list_events`` and ``domain.events.counts`` (three
  statements for all of them).

Nothing here is written. Times are absolute (the page counts down itself), so the answer only
changes when something real does, and the API can answer ``304`` to an unchanged ETag.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.creator_session.service import DEPLOY_STATES, window_of
from pathcreators.deployments.models import Deployment
from pathcreators.domain.events.counts import event_counts
from pathcreators.domain.events.models import Event
from pathcreators.domain.events.schemas import EventCountsOut
from pathcreators.domain.events.service import list_events, status_of
from pathcreators.domain.intake.devices import DeviceMatrix
from pathcreators.domain.teams.mine import PHASE_RANK, EventPhase, MyTeam, my_teams, phase_of
from pathcreators.domain.teams.models import MemberRole, Team, TeamStatus
from pathcreators.domain.teams.schemas import IntakeProgressOut, NextActionOut
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.gateway.quota.views import usage_view
from pathcreators.home.schemas import (
    LIMIT_LABELS,
    HomeAIOut,
    HomeDeployOut,
    HomeEnvironmentOut,
    HomeEventBriefOut,
    HomeManagedEventOut,
    HomeOut,
    HomeStatusOut,
    HomeTeamOut,
    HomeWindowOut,
)
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.spend.costs import max_ai_budgets_micros
from pathcreators.team_readiness.service import environment_of

MANAGED_EVENTS_MAX = 20

Role = Literal["admin", "manager", "leader", "builder", "participant", "newcomer"]


async def _status_strip(db: AsyncSession, item: MyTeam, now: datetime) -> HomeStatusOut:
    team, event = item.team, item.event
    newest = (Deployment.started_at.desc(), Deployment.created_at.desc())
    latest_status = (
        select(Deployment.status)
        .where(Deployment.team_id == Team.id)
        .order_by(*newest)
        .limit(1)
        .correlate(Team)
        .scalar_subquery()
    )
    latest_finished = (
        select(Deployment.finished_at)
        .where(Deployment.team_id == Team.id)
        .order_by(*newest)
        .limit(1)
        .correlate(Team)
        .scalar_subquery()
    )
    quota, env_state, app_url, deploy_status, finished_at = (
        await db.execute(
            select(
                TeamQuota,
                TeamEnvironment.state,
                TeamEnvironment.app_url,
                latest_status,
                latest_finished,
            )
            .select_from(Team)
            .outerjoin(TeamQuota, (TeamQuota.team_id == Team.id) & (TeamQuota.service == AI))
            .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
            .where(Team.id == team.id)
        )
    ).one()
    caps = await max_ai_budgets_micros(db, event, [team.id]) if quota is not None else {}
    usage = usage_view(team, event, quota, ai_cap_micros=caps.get(team.id))
    environment = environment_of(team.status, env_state, event_over=now >= event.ends_at)
    window = window_of(event, now)
    return HomeStatusOut(
        deploy=HomeDeployOut(
            state=DEPLOY_STATES.get(deploy_status or "", "never_deployed"),
            app_url=app_url,
            finished_at=finished_at,
        ),
        environment=HomeEnvironmentOut(state=environment, ready=environment == "ready"),
        ai=HomeAIOut(
            status=usage.status,
            percent_used=usage.percent_used,
            limiting=usage.limiting,
            limiting_label=LIMIT_LABELS.get(usage.limiting) if usage.limiting else None,
            budget_percent_used=usage.budget_percent_used,
            message=usage.message,
        ),
        window=HomeWindowOut(
            state=window.state, opens_at=event.window_opens_at, closes_at=event.window_closes_at
        ),
    )


def _event_brief(event: Event) -> HomeEventBriefOut:
    return HomeEventBriefOut(
        id=event.id,
        name=event.name,
        timezone=event.timezone,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        window_opens_at=event.window_opens_at,
        window_closes_at=event.window_closes_at,
    )


async def _team_out(db: AsyncSession, item: MyTeam, now: datetime) -> HomeTeamOut:
    return HomeTeamOut(
        id=item.team.id,
        name=item.team.name,
        status=TeamStatus(item.team.status),
        my_role=item.role,
        is_builder=item.is_builder,
        event=_event_brief(item.event),
        event_phase=item.phase,
        my_intake=IntakeProgressOut(
            status=item.intake.status,
            step=item.intake.step,
            steps=item.intake.steps,
            next_field=item.intake.next_field,
            editable=item.intake.editable,
        ),
        next_action=NextActionOut(
            kind=item.next_action.kind, label=item.next_action.label, href=item.next_action.href
        ),
        status_strip=await _status_strip(db, item, now),
    )


async def _managed(
    db: AsyncSession, within: Collection[uuid.UUID] | None, now: datetime
) -> list[HomeManagedEventOut]:
    events = await list_events(db, within=within)

    def key(event: Event) -> tuple[int, float]:
        """Live (ending soonest), upcoming (soonest), past (most recent)."""
        phase = phase_of(event, now)
        if phase is EventPhase.UPCOMING:
            return PHASE_RANK[phase], event.starts_at.timestamp()
        sign = -1 if phase is EventPhase.PAST else 1
        return PHASE_RANK[phase], sign * event.ends_at.timestamp()

    events = sorted(events, key=key)[:MANAGED_EVENTS_MAX]
    counts = await event_counts(db, [e.id for e in events])
    return [
        HomeManagedEventOut(
            id=e.id,
            name=e.name,
            timezone=e.timezone,
            starts_at=e.starts_at,
            ends_at=e.ends_at,
            window_closes_at=e.window_closes_at,
            phase=phase_of(e, now),
            status=status_of(e, now),
            counts=EventCountsOut.of(counts[e.id]),
            href=f"/events/{e.id}",
        )
        for e in events
    ]


async def home(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    is_admin: bool,
    managed: Collection[uuid.UUID] | None,
    manages_any: bool,
    matrix: DeviceMatrix,
    now: datetime,
) -> HomeOut:
    """``managed``: the events the person manages (``None``: every event); ``manages_any``:
    whether to show the events section at all."""
    teams = await my_teams(db, user_id, matrix=matrix, now=now)
    taking_part = [t for t in teams if t.team.status != TeamStatus.WITHDRAWN.value]
    current = taking_part[0] if taking_part else None
    role: Role
    if is_admin:
        role = "admin"
    elif manages_any:
        role = "manager"
    elif current is None:
        role = "newcomer"
    elif current.role is MemberRole.LEADER:
        role = "leader"
    else:
        role = "builder" if current.is_builder else "participant"
    return HomeOut(
        role=role,
        team=await _team_out(db, current, now) if current is not None else None,
        other_teams=len(teams) - (1 if current is not None else 0),
        managed_events=await _managed(db, managed, now) if manages_any else None,
    )
