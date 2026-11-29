"""Deploy records (GIT-07) and the team page's view of them (HOST-02).

``record_report``: a verified run reports ``started``, ``succeeded`` or ``failed``. The
repository (by GitHub's numeric id, from the token) must be a PathCreators team repository; its
team gets the record. One row per run attempt: ``started`` makes it, the end report finishes
it. Reports are idempotent and never go backwards: a late ``started`` doesn't reopen a finished
deploy, and the first final status stands. An end report without a start (the start report
was lost) still makes the row. Each identity token is used once: its ``jti`` is kept until it
expires, in the same transaction as the record, so a replayed token gets 409.

``team_deployments``: for the team page. Members, the event's managers and admins; anyone else
gets the same 404 as for a team that doesn't exist (``team_repos.service.access``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.deployments.metrics import deploys
from pathcreators.deployments.models import Deployment, DeploymentTokenUse, DeployStatus
from pathcreators.deployments.oidc import RunIdentity
from pathcreators.deployments.schemas import (
    DeploymentOut,
    DeployState,
    PageState,
    ReportStatus,
    TeamDeploymentsOut,
)
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.security.auth.roles import Principal
from pathcreators.team_repos.models import TeamRepository
from pathcreators.team_repos.service import access

log = structlog.get_logger(__name__)


class DeployReportError(Exception):
    def __init__(self, code: str, message: str, status: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def log_url(settings: DeploymentSettings, run: RunIdentity) -> str:
    base = settings.deployments_github_web_url.rstrip("/")
    return f"{base}/{run.repository}/actions/runs/{run.run_id}/attempts/{run.run_attempt}"


async def record_report(
    db: AsyncSession,
    run: RunIdentity,
    status: ReportStatus,
    message: str | None,
    *,
    settings: DeploymentSettings,
    org: str | None,
    now: datetime | None = None,
) -> Deployment:
    """Record one report from a verified run; commits."""
    now = now or datetime.now(UTC)
    if org and run.repository_owner != org.lower():
        raise DeployReportError(
            "unknown_repository", "This repository isn't a PathCreators team repository.", 403
        )
    repo = (
        await db.scalars(
            select(TeamRepository).where(TeamRepository.github_id == run.repository_id)
        )
    ).one_or_none()
    if repo is None:
        raise DeployReportError(
            "unknown_repository", "This repository isn't a PathCreators team repository.", 403
        )
    # One use per token, kept until it expires (the same transaction as the record).
    await db.execute(delete(DeploymentTokenUse).where(DeploymentTokenUse.expires_at < now))
    used = await db.scalar(
        insert(DeploymentTokenUse)
        .values(jti=run.jti, expires_at=max(run.expires_at, now))
        .on_conflict_do_nothing(index_elements=["jti"])
        .returning(DeploymentTokenUse.jti)
    )
    if used is None:
        await db.rollback()
        raise DeployReportError(
            "token_used", "This token has already been used. Ask GitHub for a new one.", 409
        )
    # Make the row if this run has none yet (two reports at once: one insert wins).
    await db.execute(
        insert(Deployment)
        .values(
            id=uuid.uuid4(),
            team_id=repo.team_id,
            event_id=repo.event_id,
            repository_github_id=run.repository_id,
            commit_sha=run.sha,
            run_id=run.run_id,
            run_attempt=run.run_attempt,
            status=DeployStatus.IN_PROGRESS.value,
            started_at=now,
            log_url=log_url(settings, run),
            actor=run.actor,
        )
        .on_conflict_do_nothing(constraint="uq_deployments_team_run")
    )
    row = (
        await db.scalars(
            select(Deployment)
            .where(
                Deployment.team_id == repo.team_id,
                Deployment.run_id == run.run_id,
                Deployment.run_attempt == run.run_attempt,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()
    if status != "started" and row.status == DeployStatus.IN_PROGRESS.value:
        row.status = status
        row.finished_at = now
        row.message = message
        deploys().labels(outcome=status).inc()
        log.info(
            "deployments.finished",
            team_id=str(row.team_id),
            status=status,
            seconds=round((now - row.started_at).total_seconds(), 1),
        )
    elif status == "started":
        log.info("deployments.started", team_id=str(row.team_id), run_id=run.run_id)
    await db.commit()
    return row


def _state(row: Deployment, now: datetime, settings: DeploymentSettings) -> DeployState:
    if row.status == DeployStatus.IN_PROGRESS.value and now - row.started_at > timedelta(
        minutes=settings.deployments_stale_after_minutes
    ):
        return "stalled"
    return row.status  # type: ignore[return-value]


def _out(row: Deployment, now: datetime, settings: DeploymentSettings) -> DeploymentOut:
    return DeploymentOut(
        id=row.id,
        commit_sha=row.commit_sha,
        short_sha=row.commit_sha[:7],
        status=_state(row, now, settings),
        started_at=row.started_at,
        finished_at=row.finished_at,
        log_url=row.log_url,
        actor=row.actor,
        message=row.message,
    )


async def team_deployments(
    db: AsyncSession,
    team_id: uuid.UUID,
    user: Principal,
    *,
    settings: DeploymentSettings,
    now: datetime | None = None,
) -> TeamDeploymentsOut:
    await access(db, team_id, user)
    now = now or datetime.now(UTC)
    env = (
        await db.scalars(select(TeamEnvironment).where(TeamEnvironment.team_id == team_id))
    ).one_or_none()
    rows = list(
        await db.scalars(
            select(Deployment)
            .where(Deployment.team_id == team_id)
            .order_by(Deployment.started_at.desc(), Deployment.created_at.desc())
            .limit(settings.deployments_recent_limit)
        )
    )
    live_row = next((r for r in rows if r.status == DeployStatus.SUCCEEDED.value), None)
    if live_row is None and rows:  # older than the recent page
        live_row = (
            await db.scalars(
                select(Deployment)
                .where(
                    Deployment.team_id == team_id,
                    Deployment.status == DeployStatus.SUCCEEDED.value,
                )
                .order_by(Deployment.started_at.desc())
                .limit(1)
            )
        ).one_or_none()
    recent = [_out(r, now, settings) for r in rows]
    latest = recent[0] if recent else None
    app_url = env.app_url if env is not None else None
    state: PageState
    if latest is not None:
        state = {
            "in_progress": "deploying",
            "succeeded": "live",
            "failed": "failed",
            "stalled": "failed",
        }[latest.status]  # type: ignore[assignment]
    else:
        state = "never_deployed" if app_url else "no_address"
    return TeamDeploymentsOut(
        team_id=team_id,
        state=state,
        app_url=app_url,
        live=_out(live_row, now, settings) if live_row is not None else None,
        latest=latest,
        recent=recent,
    )
