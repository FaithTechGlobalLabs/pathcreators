"""Every team of one event, with its readiness and usage (E12.S1, OPS-01).

**A fixed number of statements, whatever the number of teams.** ``event_overview`` runs two:

1. the members of the event's teams with their intakes (``intake_summary.service.members_of``,
   so "complete", "missing username" and "unconfirmed" follow the intake's own rules), and
2. one statement for everything else, one row per team: the team, its environment, its
   repository and its AI quota (joined), plus per-team aggregates of the environment's parts,
   the repository invitations, Creator sign-ins, deploys and help requests (grouped
   subqueries, each filtered to the event through an index).

Design usage comes from a provider the design gateway registers (``design.py``), called once
per event. ``tests/db/test_console_overview.py`` checks the statement count doesn't grow with
the event and that a seeded 50-team event answers well inside the 3-second target.

Who is on it: teams still taking part (pending, approved, rejected), as in the intake summary.
Withdrawn teams have no members and nothing to look after. Read-only; never commits.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Select, String, and_, distinct, func, select
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by, distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.console_overview.attention import (
    INVITE_STALE_AFTER,
    AttentionFacts,
    reasons,
    urgency,
)
from pathcreators.console_overview.design import design_usage
from pathcreators.console_overview.schemas import (
    EventOverviewOut,
    OverviewAIUsageOut,
    OverviewCountsOut,
    OverviewDatabaseOut,
    OverviewDeployOut,
    OverviewHelpOut,
    OverviewIntakeOut,
    OverviewInvitesOut,
    OverviewMembersOut,
    OverviewOnboardingOut,
    OverviewPartOut,
    OverviewProvisioningOut,
    OverviewRepoOut,
    OverviewStage,
    OverviewUsernamesOut,
    TeamOverviewOut,
)
from pathcreators.deployments.models import Deployment, DeployStatus
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import DeviceMatrix
from pathcreators.domain.intake.github import GitHubState
from pathcreators.domain.intake.service import OPEN_TEAM_STATUSES
from pathcreators.domain.intake_summary.service import MemberFacts, members_of, mix_of
from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.gateway.quota.views import usage_view
from pathcreators.help.models import HelpRequest, HelpStatus
from pathcreators.orchestrator.state.machine import EnvState, PartState
from pathcreators.orchestrator.state.models import (
    DatabaseSizeState,
    TeamEnvironment,
    TeamEnvironmentPart,
)
from pathcreators.security.device.models import BuilderToken
from pathcreators.spend.costs import max_ai_budgets_micros
from pathcreators.team_repos.models import (
    CollaboratorStatus,
    TeamRepoCollaborator,
    TeamRepository,
)

INVITED = (
    CollaboratorStatus.PENDING,
    CollaboratorStatus.ACCEPTED,
    CollaboratorStatus.EXPIRED,
    CollaboratorStatus.FAILED,
    CollaboratorStatus.ACCOUNT_GONE,
)
"""Invitations of current members, in any outcome (not ones being taken away)."""
INVITE_PROBLEMS = (
    CollaboratorStatus.EXPIRED,
    CollaboratorStatus.FAILED,
    CollaboratorStatus.ACCOUNT_GONE,
    CollaboratorStatus.REMOVAL_FAILED,
)

PART_ORDER = {"namespace": 0, "database": 1, "repository": 2, "web_address": 3}
"""The order the console shows parts in (as the team-environments panel does)."""

STAGE_OF_ENV: dict[EnvState, OverviewStage] = {
    EnvState.APPROVED: OverviewStage.SETTING_UP,
    EnvState.PROVISIONING: OverviewStage.SETTING_UP,
    EnvState.FAILED: OverviewStage.FAILED,
    EnvState.AWAITING_REPO: OverviewStage.AWAITING_REPO,
    EnvState.CREATING_REPO: OverviewStage.AWAITING_REPO,
    EnvState.READY: OverviewStage.READY,
    EnvState.ACTIVE: OverviewStage.ACTIVE,
    EnvState.CLOSED: OverviewStage.CLOSED,
    EnvState.ARCHIVED: OverviewStage.CLOSED,
    EnvState.REMOVING: OverviewStage.REMOVING,
}


def stage_of(team_status: str, env_state: EnvState | None) -> OverviewStage:
    if team_status == TeamStatus.PENDING.value:
        return OverviewStage.AWAITING_APPROVAL
    if team_status == TeamStatus.REJECTED.value:
        return OverviewStage.REJECTED
    if env_state is None:
        return OverviewStage.SETTING_UP
    return STAGE_OF_ENV[env_state]


def _count_where(condition: Any) -> Any:
    return func.count().filter(condition)


def team_rows(event_id: uuid.UUID, now: datetime) -> Select[Any]:
    """One row per team of the event that is taking part, with every aggregate (statement 2)."""
    team_ids = select(Team.id).where(Team.event_id == event_id)

    p = TeamEnvironmentPart
    parts = (
        select(
            p.environment_id.label("environment_id"),
            func.array_agg(aggregate_order_by(p.part, p.part), type_=ARRAY(String)).label("names"),
            func.array_agg(aggregate_order_by(p.state, p.part), type_=ARRAY(String)).label(
                "states"
            ),
        )
        .join(TeamEnvironment, TeamEnvironment.id == p.environment_id)
        .where(TeamEnvironment.event_id == event_id)
        .group_by(p.environment_id)
        .subquery("parts")
    )

    c = TeamRepoCollaborator
    invites = (
        select(
            TeamRepository.team_id.label("team_id"),
            _count_where(c.status.in_(INVITED)).label("invited"),
            _count_where(c.status == CollaboratorStatus.ACCEPTED).label("accepted"),
            _count_where(c.status == CollaboratorStatus.PENDING).label("pending"),
            _count_where(
                and_(
                    c.status == CollaboratorStatus.PENDING,
                    c.invited_at < now - INVITE_STALE_AFTER,
                )
            ).label("pending_stale"),
            _count_where(c.status.in_(INVITE_PROBLEMS)).label("failed"),
        )
        .join(TeamRepository, TeamRepository.id == c.repository_id)
        # Only invitations of people on the team now (someone who left isn't chased).
        .join(
            Membership,
            and_(Membership.team_id == TeamRepository.team_id, Membership.user_id == c.user_id),
        )
        .where(TeamRepository.event_id == event_id)
        .group_by(TeamRepository.team_id)
        .subquery("invites")
    )

    # A builder is onboarded once they have signed in with Creator for this team (any token,
    # even one since signed out); only people who are builders on the team now count.
    t = BuilderToken
    onboarded = (
        select(t.team_id.label("team_id"), func.count(distinct(t.user_id)).label("onboarded"))
        .join(
            Membership,
            and_(
                Membership.team_id == t.team_id,
                Membership.user_id == t.user_id,
                Membership.is_builder.is_(True),
            ),
        )
        .where(t.team_id.in_(team_ids))
        .group_by(t.team_id)
        .subquery("onboarded")
    )

    d = Deployment
    last_deploy = (
        select(
            d.team_id.label("team_id"),
            d.status.label("status"),
            d.started_at.label("started_at"),
            d.finished_at.label("finished_at"),
            d.log_url.label("log_url"),
        )
        .where(d.team_id.in_(team_ids))
        .ext(distinct_on(d.team_id))
        .order_by(d.team_id, d.started_at.desc(), d.run_attempt.desc())
        .subquery("last_deploy")
    )
    deployed = (
        select(
            d.team_id.label("team_id"),
            func.bool_or(d.status == DeployStatus.SUCCEEDED).label("ok"),
        )
        .where(d.team_id.in_(team_ids))
        .group_by(d.team_id)
        .subquery("deployed")
    )

    h = HelpRequest
    help_ = (
        select(
            h.team_id.label("team_id"),
            _count_where(h.status == HelpStatus.OPEN).label("open"),
            _count_where(h.status == HelpStatus.IN_PROGRESS).label("in_progress"),
            func.min(h.created_at).label("oldest_at"),
        )
        .where(h.event_id == event_id, h.status != HelpStatus.RESOLVED)
        .group_by(h.team_id)
        .subquery("help")
    )

    return (
        select(
            Team,
            TeamEnvironment,
            TeamRepository,
            TeamQuota,
            parts.c.names,
            parts.c.states,
            invites.c.invited,
            invites.c.accepted,
            invites.c.pending,
            invites.c.pending_stale,
            invites.c.failed,
            onboarded.c.onboarded,
            last_deploy.c.status,
            last_deploy.c.started_at,
            last_deploy.c.finished_at,
            last_deploy.c.log_url,
            deployed.c.ok,
            help_.c.open,
            help_.c.in_progress,
            help_.c.oldest_at,
        )
        .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
        .outerjoin(parts, parts.c.environment_id == TeamEnvironment.id)
        .outerjoin(TeamRepository, TeamRepository.team_id == Team.id)
        .outerjoin(invites, invites.c.team_id == Team.id)
        .outerjoin(onboarded, onboarded.c.team_id == Team.id)
        .outerjoin(TeamQuota, and_(TeamQuota.team_id == Team.id, TeamQuota.service == AI))
        .outerjoin(last_deploy, last_deploy.c.team_id == Team.id)
        .outerjoin(deployed, deployed.c.team_id == Team.id)
        .outerjoin(help_, help_.c.team_id == Team.id)
        .where(Team.event_id == event_id, Team.status.in_(sorted(OPEN_TEAM_STATUSES)))
    )


def _ai(
    team: Team, event: Event, quota: TeamQuota | None, ai_cap_micros: int | None
) -> OverviewAIUsageOut:
    view = usage_view(team, event, quota, ai_cap_micros=ai_cap_micros)
    return OverviewAIUsageOut(
        status=view.status,
        percent_used=view.percent_used,
        limiting=view.limiting,
        used_usd=view.used_usd,
        budget_usd=view.budget_usd,
        spend_cap_usd=view.spend_cap_usd,
    )


def team_overview(
    row: Any,
    members: Sequence[MemberFacts],
    event: Event,
    *,
    window_open: bool,
    default_db_limit_mb: int,
    design: OverviewAIUsageOut | None = None,
    ai_cap_micros: int | None = None,
) -> TeamOverviewOut:
    team: Team = row.Team
    env: TeamEnvironment | None = row.TeamEnvironment
    repo: TeamRepository | None = row.TeamRepository
    mix = mix_of(members)
    builders = [m for m in members if m.is_builder]
    usernames = OverviewUsernamesOut(
        verified=sum(m.github == GitHubState.VERIFIED for m in builders),
        unverified=sum(m.github_unverified for m in builders),
        missing=sum(m.github_missing for m in builders),
    )
    env_state = EnvState(env.state) if env is not None else None
    parts = sorted(
        (
            OverviewPartOut(part=name, state=PartState(state))
            for name, state in zip(row.names or [], row.states or [], strict=True)
        ),
        key=lambda p: (PART_ORDER.get(p.part, len(PART_ORDER)), p.part),
    )
    repo_out = OverviewRepoOut(
        created=repo is not None and repo.github_id is not None,
        requested=repo is not None,
        url=(repo.html_url if repo is not None else None) or (env.repo_url if env else None),
        problem=repo is not None and bool(repo.last_error or repo.orphaned_full_name),
    )
    invites = OverviewInvitesOut(
        invited=row.invited or 0,
        accepted=row.accepted or 0,
        pending=row.pending or 0,
        pending_over_24h=row.pending_stale or 0,
        failed=row.failed or 0,
    )
    onboarding = OverviewOnboardingOut(onboarded=row.onboarded or 0, builders=mix.builders)
    ai = _ai(team, event, row.TeamQuota, ai_cap_micros)
    last_deploy = (
        OverviewDeployOut(
            status=row.status,
            started_at=row.started_at,
            finished_at=row.finished_at,
            log_url=row.log_url,
        )
        if row.started_at is not None
        else None
    )
    help_out = OverviewHelpOut(
        open=row.open or 0, in_progress=row.in_progress or 0, oldest_at=row.oldest_at
    )
    database = (
        OverviewDatabaseOut(
            state=DatabaseSizeState(env.database_size_state),
            bytes=env.database_size_bytes,
            limit_mb=env.database_size_limit_mb or default_db_limit_mb,
        )
        if env is not None
        else None
    )
    attention = reasons(
        AttentionFacts(
            team_status=team.status,
            window_open=window_open,
            builders=mix.builders,
            usernames_missing=usernames.missing,
            usernames_unverified=usernames.unverified,
            environment_state=env_state,
            part_states=tuple(p.state for p in parts),
            repo_created=repo_out.created,
            repo_problem=repo_out.problem,
            invites_pending_stale=invites.pending_over_24h,
            invites_failed=invites.failed,
            onboarded_builders=onboarding.onboarded,
            ai_percent_used=ai.percent_used,
            ai_set_up=ai.status != "not_set_up",
            deployed_ok=bool(row.ok),
            last_deploy_failed=last_deploy is not None
            and last_deploy.status == DeployStatus.FAILED,
            help_open=help_out.open + help_out.in_progress,
            database_state=database.state if database is not None else None,
        )
    )
    return TeamOverviewOut(
        team_id=team.id,
        team_name=team.name,
        team_status=team.status,
        stage=stage_of(team.status, env_state),
        needs_attention=bool(attention),
        attention=attention,
        members=OverviewMembersOut(
            total=mix.members, builders=mix.builders, participants=mix.participants
        ),
        intake=OverviewIntakeOut(complete=mix.status.complete, total=mix.members),
        usernames=usernames,
        provisioning=OverviewProvisioningOut(
            state=env_state, parts=parts, last_error=env.last_error if env else None
        ),
        repo=repo_out,
        invites=invites,
        onboarding=onboarding,
        ai=ai,
        design=design,
        last_deploy=last_deploy,
        deployed_ok=bool(row.ok),
        help=help_out,
        database=database,
    )


async def event_overview(
    db: AsyncSession,
    event: Event,
    matrix: DeviceMatrix,
    *,
    now: datetime,
    default_db_limit_mb: int,
) -> EventOverviewOut:
    members: dict[uuid.UUID, list[MemberFacts]] = defaultdict(list)
    for m in await members_of(db, matrix, event_id=event.id):
        members[m.team.id].append(m)
    window_open = event.window_opens_at <= now < event.window_closes_at
    rows = (await db.execute(team_rows(event.id, now))).all()
    designs = await design_usage(db, event, [row.Team for row in rows])
    # E13.S3: usage is measured against what the gateway enforces (the cap minus fixed costs).
    ai_caps = await max_ai_budgets_micros(db, event, [row.Team.id for row in rows])
    teams = sorted(
        (
            team_overview(
                row,
                members.get(row.Team.id, []),
                event,
                window_open=window_open,
                default_db_limit_mb=default_db_limit_mb,
                design=designs.get(row.Team.id),
                ai_cap_micros=ai_caps.get(row.Team.id),
            )
            for row in rows
        ),
        key=lambda t: (*urgency(t.attention), t.team_name.casefold(), str(t.team_id)),
    )
    by_stage = dict.fromkeys(OverviewStage, 0)
    for t in teams:
        by_stage[t.stage] += 1
    return EventOverviewOut(
        event_id=event.id,
        event_name=event.name,
        event_timezone=event.timezone,
        window_opens_at=event.window_opens_at,
        window_closes_at=event.window_closes_at,
        window_open=window_open,
        generated_at=now,
        counts=OverviewCountsOut(
            teams=len(teams),
            needs_attention=sum(t.needs_attention for t in teams),
            by_stage=by_stage,
        ),
        teams=teams,
    )
