"""The platform's own retention policies (NFR-11). Periods: ``settings.py``.

* ``intake.needs``: support needs (the sensitive intake answer), when the event ends.
* ``intake.answers``: the whole intake, GitHub username and id included, and its reminder log,
  30 days after the event ends (when the close policy, D-10, ends).
* ``teams.email_invites``: email invites and the address each went to, 30 days after the
  invite stopped working (used, revoked or expired).
* ``outbox.events``: handled domain events (payloads hold user ids) and their delivery rows,
  after 30 days; failed ones after 90.
* ``github.webhook_deliveries``: GitHub delivery ids kept to ignore redeliveries, 30 days.
* ``github.stuck_removals``: the GitHub login on an invitation row GitHub keeps refusing to
  remove, 7 days after the last refusal (the row is flagged for a person).
* ``audit.erased_details``: GitHub ids or logins that background work wrote into audit entries
  about a deleted account, every run.
* ``auth.sessions``: expired sessions and old sign-in emails (``security/auth/maintenance``),
  hourly, by the ``auth.purge_expired`` job (not scheduled again here).

Each returns how many rows it touched; the runner (``retention.py``) audits that count.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import ColumnElement, ScalarSelect, and_, delete, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake_summary.models import IntakeReminder
from pathcreators.domain.teams.models import InviteKind, Membership, TeamInvite
from pathcreators.outbox.models import OutboxEvent
from pathcreators.privacy.registry import retention_policy
from pathcreators.privacy.settings import PrivacySettings
from pathcreators.security.auth.maintenance import purge_expired
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import (
    CollaboratorStatus,
    GitHubWebhookDelivery,
    TeamRepoCollaborator,
)

log = structlog.get_logger(__name__)

REMOVED = "[removed]"
STUCK_NOTE = (
    "GitHub keeps refusing to remove this access. The login was dropped for privacy: an org "
    "owner should remove the account on GitHub by hand."
)


BATCH = 1000
"""Rows per DELETE statement: a big backlog goes in bounded statements, not one huge one."""


async def _delete_batched(
    db: AsyncSession, model: Any, key: InstrumentedAttribute[Any], *where: ColumnElement[bool]
) -> int:
    """Delete the rows matching ``where``, ``BATCH`` at a time, in the caller's transaction."""
    total = 0
    while True:
        chosen = select(key).where(*where).limit(BATCH).scalar_subquery()
        result = await db.execute(delete(model).where(key.in_(chosen)))
        removed = int(getattr(result, "rowcount", 0) or 0)
        total += removed
        if removed < BATCH:
            return total


def _settings() -> PrivacySettings:
    return get_settings(PrivacySettings)


def _memberships_of_events_ended_before(cutoff: datetime) -> ScalarSelect[uuid.UUID]:
    return (
        select(Membership.id)
        .join(Event, Event.id == Membership.event_id)
        .where(Event.ends_at <= cutoff)
        .scalar_subquery()
    )


@retention_policy(
    "intake.needs",
    description="Support needs are cleared from the intake when the event ends "
    "(PATHCREATORS_PRIVACY_INTAKE_NEEDS_DAYS after, default 0).",
)
async def clear_intake_needs(db: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=_settings().privacy_intake_needs_days)
    result = await db.execute(
        update(Intake)
        .where(
            Intake.membership_id.in_(_memberships_of_events_ended_before(cutoff)),
            Intake.needs.is_not(None),
        )
        .values(needs=None)
        .returning(Intake.id)
    )
    return len(result.all())


@retention_policy(
    "intake.answers",
    description="The whole intake (GitHub username and id included) and the reminder log are "
    "deleted 30 days after the event ends, when the close policy (D-10) ends "
    "(PATHCREATORS_PRIVACY_INTAKE_DAYS).",
)
async def delete_intakes(db: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=_settings().privacy_intake_days)
    intakes = await _delete_batched(
        db,
        Intake,
        Intake.id,
        Intake.membership_id.in_(_memberships_of_events_ended_before(cutoff)),
    )
    reminders = await _delete_batched(
        db,
        IntakeReminder,
        IntakeReminder.id,
        IntakeReminder.event_id.in_(
            select(Event.id).where(Event.ends_at <= cutoff).scalar_subquery()
        ),
    )
    return intakes + reminders


@retention_policy(
    "teams.email_invites",
    description="Email invites, and the address each went to, are deleted 30 days after they "
    "were used, revoked or expired (PATHCREATORS_PRIVACY_EMAIL_INVITE_DAYS).",
)
async def delete_email_invites(db: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=_settings().privacy_email_invite_days)
    return await _delete_batched(
        db,
        TeamInvite,
        TeamInvite.id,
        TeamInvite.kind == InviteKind.EMAIL.value,
        or_(
            TeamInvite.expires_at <= cutoff,
            TeamInvite.used_at <= cutoff,
            TeamInvite.revoked_at <= cutoff,
        ),
    )


@retention_policy(
    "outbox.events",
    description="Handled domain events (their payloads hold user ids) and their delivery rows "
    "are deleted after 30 days (PATHCREATORS_PRIVACY_OUTBOX_DAYS); failed ones after 90 "
    "(PATHCREATORS_PRIVACY_OUTBOX_FAILED_DAYS). Waiting events are never touched.",
)
async def delete_outbox_events(db: AsyncSession, now: datetime) -> int:
    settings = _settings()
    handled = now - timedelta(days=settings.privacy_outbox_days)
    failed = now - timedelta(days=settings.privacy_outbox_failed_days)
    return await _delete_batched(
        db,
        OutboxEvent,
        OutboxEvent.id,
        or_(
            and_(OutboxEvent.dispatched_at.is_not(None), OutboxEvent.dispatched_at <= handled),
            and_(OutboxEvent.failed_at.is_not(None), OutboxEvent.failed_at <= failed),
        ),
    )


@retention_policy(
    "github.webhook_deliveries",
    description="GitHub webhook delivery ids (kept to ignore redeliveries) are deleted after 30 "
    "days (PATHCREATORS_PRIVACY_WEBHOOK_DELIVERY_DAYS).",
)
async def delete_webhook_deliveries(db: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=_settings().privacy_webhook_delivery_days)
    return await _delete_batched(
        db,
        GitHubWebhookDelivery,
        GitHubWebhookDelivery.guid,
        GitHubWebhookDelivery.received_at <= cutoff,
    )


@retention_policy(
    "github.stuck_removals",
    description="When GitHub keeps refusing to take a former member's access away, their "
    "GitHub login is dropped from the invitation row 7 days after the last refusal and the row "
    "is flagged for a person (PATHCREATORS_PRIVACY_GITHUB_REMOVAL_DAYS). The numeric GitHub id "
    "stays: the sync still needs it to retry.",
)
async def drop_stuck_removal_logins(db: AsyncSession, now: datetime) -> int:
    cutoff = now - timedelta(days=_settings().privacy_github_removal_days)
    result = await db.execute(
        update(TeamRepoCollaborator)
        .where(
            TeamRepoCollaborator.status == CollaboratorStatus.REMOVAL_FAILED.value,
            TeamRepoCollaborator.updated_at <= cutoff,
            TeamRepoCollaborator.github_login != REMOVED,
        )
        .values(
            github_login=REMOVED,
            accepted_login=None,
            last_error=STUCK_NOTE,
        )
        .returning(TeamRepoCollaborator.id, TeamRepoCollaborator.repository_id)
    )
    rows = result.all()
    if rows:
        # Flag it: somebody has to take this access away on GitHub by hand.
        log.warning(
            "privacy.github_removal_stuck",
            rows=len(rows),
            repositories=sorted({str(r.repository_id) for r in rows}),
        )
    return len(rows)


@retention_policy(
    "audit.erased_details",
    description="GitHub ids or logins that background work (the repository sync taking access "
    "away) wrote into audit entries about a deleted account are replaced with [removed].",
)
async def scrub_erased_audit(db: AsyncSession, now: datetime) -> int:
    return int(await db.scalar(text("SELECT public.privacy_scrub_erased_audit()")) or 0)


@retention_policy(
    "auth.sessions",
    description="Expired sessions and sign-in emails older than a day are deleted, hourly, by "
    "the auth.purge_expired job (PATHCREATORS_JOBS_AUTH_PURGE_SECONDS).",
    scheduled=False,
    dry_run_safe=False,
)
async def purge_sessions(db: AsyncSession, now: datetime) -> int:
    idle = get_settings(AuthSettings).auth_session_idle_seconds
    result = await purge_expired(db, idle_seconds=idle, now=now)
    return result.sessions + result.sign_in_emails
