"""``session_status``: everything Creator shows about the builder's team, in two small queries.

The first joins the token's team, event, membership, intake, AI quota, repository and project;
the second reads the latest deployment and the app address. Nothing is written, so the
endpoint stays cheap at one call a minute per builder (CRT-03).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.creator_session.plugins import PluginBundle
from pathcreators.creator_session.schemas import (
    CreatorSessionOut,
    DeployState,
    SessionAIOut,
    SessionDeployOut,
    SessionEventOut,
    SessionPluginOut,
    SessionRepositoryOut,
    SessionTeamOut,
    SessionWindowOut,
    WindowState,
)
from pathcreators.deployments.models import Deployment, DeployStatus
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.models import Intake, TeamProject
from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.domain.users.models import User
from pathcreators.gateway.quota.models import AI, TeamQuota
from pathcreators.gateway.quota.views import usage_view
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.security.device.models import BuilderToken
from pathcreators.spend.costs import max_ai_budgets_micros
from pathcreators.team_repos.models import TeamRepository

SUMMARY_MAX = 280
DEPLOY_STATES: dict[str, DeployState] = {
    "in_progress": "deploying",
    "succeeded": "live",
    "failed": "failed",
}


def window_of(event: Event, now: datetime) -> SessionWindowOut:
    state: WindowState
    if now < event.window_opens_at:
        state = "not_open"
    elif now >= event.window_closes_at:
        state = "closed"
    else:
        state = "open"
    return SessionWindowOut(
        state=state,
        seconds_left=max(0, int((event.window_closes_at - now).total_seconds())),
        opens_in_seconds=max(0, int((event.window_opens_at - now).total_seconds())),
    )


def _summary(text: str | None) -> str | None:
    if not text or not text.strip():
        return None
    text = " ".join(text.split())
    return text if len(text) <= SUMMARY_MAX else text[: SUMMARY_MAX - 1].rstrip() + "…"


async def session_status(
    db: AsyncSession,
    token: BuilderToken,
    *,
    now: datetime,
    base_url: str,
    plugin: PluginBundle | None,
    plugin_event_pinned: bool,
    max_age_seconds: int,
) -> CreatorSessionOut:
    row = (
        await db.execute(
            select(
                User.display_name,
                Team,
                Event,
                Membership.is_builder,
                Intake.skill_level,
                TeamQuota,
                TeamRepository,
                TeamProject.summary,
            )
            .select_from(BuilderToken)
            .join(User, User.id == BuilderToken.user_id)
            .join(Team, Team.id == BuilderToken.team_id)
            .join(Event, Event.id == BuilderToken.event_id)
            .outerjoin(
                Membership,
                (Membership.team_id == BuilderToken.team_id)
                & (Membership.user_id == BuilderToken.user_id),
            )
            .outerjoin(Intake, Intake.membership_id == Membership.id)
            .outerjoin(TeamQuota, (TeamQuota.team_id == Team.id) & (TeamQuota.service == AI))
            .outerjoin(TeamRepository, TeamRepository.team_id == Team.id)
            .outerjoin(TeamProject, TeamProject.team_id == Team.id)
            .where(BuilderToken.id == token.id)
        )
    ).one()
    name, team, event, is_builder, skill_level, quota, repo, summary = row
    # The commit the address serves (the latest deploy that succeeded), if any: a failed first
    # deploy leaves nothing live, a failed later one leaves this one up (E10.S4).
    live_sha = (
        select(Deployment.commit_sha)
        .where(Deployment.team_id == Team.id, Deployment.status == DeployStatus.SUCCEEDED.value)
        .order_by(Deployment.started_at.desc())
        .limit(1)
        .correlate(Team)
        .scalar_subquery()
    )
    deploy = (
        await db.execute(
            select(TeamEnvironment.app_url, Deployment.status, Deployment.finished_at, live_sha)
            .select_from(Team)
            .outerjoin(TeamEnvironment, TeamEnvironment.team_id == Team.id)
            .outerjoin(Deployment, Deployment.team_id == Team.id)
            .where(Team.id == team.id)
            .order_by(Deployment.started_at.desc().nulls_last(), Deployment.created_at.desc())
            .limit(1)
        )
    ).one()
    app_url, deploy_status, finished_at, live_commit = deploy
    caps = await max_ai_budgets_micros(db, event, [team.id])  # what the gateway enforces (E13.S3)
    usage = usage_view(team, event, quota, ai_cap_micros=caps[team.id])
    channel = f"{base_url}/api/creator/plugin/download"
    return CreatorSessionOut(
        builder_name=name,
        team=SessionTeamOut(id=team.id, name=team.name, status=team.status),
        event=SessionEventOut(
            id=event.id,
            name=event.name,
            timezone=event.timezone,
            window_opens_at=event.window_opens_at,
            window_closes_at=event.window_closes_at,
        ),
        window=window_of(event, now),
        ai_access=bool(is_builder) and team.status == TeamStatus.APPROVED.value,
        ai=SessionAIOut(
            status=usage.status,
            percent_used=usage.percent_used,
            budget_percent_used=usage.budget_percent_used,
            message=usage.message,
        ),
        skill_level=skill_level,
        project_summary=_summary(summary),
        repository=(
            SessionRepositoryOut(name=repo.name, full_name=repo.full_name, url=repo.html_url)
            if repo is not None
            else None
        ),
        deploy=SessionDeployOut(
            state=DEPLOY_STATES.get(deploy_status or "", "never_deployed"),
            app_url=app_url,
            finished_at=finished_at,
            live_sha=live_commit[:7] if live_commit else None,
        ),
        team_page_url=f"{base_url}/teams/{team.id}",
        plugin=(
            SessionPluginOut(
                version=plugin.version,
                event_pinned=plugin_event_pinned,
                file=plugin.name,
                sha256=plugin.sha256,
                url=f"{channel}/{plugin.name}",
                checksums_url=f"{channel}/SHA256SUMS",
                signature_url=f"{channel}/SHA256SUMS.sig",
            )
            if plugin is not None
            else None
        ),
        server_time=now,
        max_age_seconds=max_age_seconds,
    )
