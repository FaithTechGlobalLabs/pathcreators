"""Applying the GitHub App's webhook deliveries (ADR-004 "Webhooks"; GIT-05).

The receiver (``api/github_webhook.py``) has already checked the signature and parsed the
event. ``handle_delivery`` records the delivery GUID **in the same transaction** as the change
it causes, so a redelivery is ignored, and a delivery whose processing failed (rolled back, the
receiver answers 500) is processed when GitHub delivers it again. It never calls GitHub:
GitHub waits at most 10 seconds.

* ``member`` ``added`` (the person accepted): their invitation is **accepted**, with the login
  GitHub says accepted it (shown on the team page).
* ``member`` ``removed``: if we were taking their access away (they left the team), they are
  forgotten; otherwise an org owner removed them on GitHub, which is shown, and they are not
  invited again automatically (only "Resend" does).
* ``organization`` events are recorded and logged only (builders are outside collaborators,
  D-14; an owner adding one to the org by hand shows up in the logs).
"""

from __future__ import annotations

from datetime import UTC, datetime

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.integrations.github.webhooks import (
    CollaboratorEvent,
    Event,
    OrgMembershipEvent,
)
from pathcreators.team_repos.models import (
    CollaboratorStatus,
    GitHubWebhookDelivery,
    TeamRepoCollaborator,
    TeamRepository,
)

log = structlog.get_logger(__name__)
GITHUB = audit.Actor.system("github")


async def already_handled(session: AsyncSession, guid: str) -> bool:
    return await session.get(GitHubWebhookDelivery, guid) is not None


async def handle_delivery(
    session: AsyncSession,
    *,
    guid: str,
    event_name: str,
    action: str | None,
    event: Event | None,
) -> bool:
    """Apply one verified delivery and record its GUID, then commit. False if that GUID was
    handled already (nothing changes). Exceptions roll everything back."""
    if await already_handled(session, guid):
        return False
    if isinstance(event, CollaboratorEvent):
        await _collaborator(session, event)
    elif isinstance(event, OrgMembershipEvent):
        log.info(
            "github.org_membership", kind=event.kind, org=event.org, github_user_id=event.user_id
        )
    session.add(
        GitHubWebhookDelivery(
            guid=guid, event=event_name[:40], action=action[:40] if action else None
        )
    )
    try:
        await session.commit()
    except IntegrityError:  # the same GUID, processed at the same moment by another worker
        await session.rollback()
        return False
    return True


async def _collaborator(session: AsyncSession, event: CollaboratorEvent) -> None:
    repo = (
        await session.scalars(
            select(TeamRepository).where(TeamRepository.github_id == event.repo_id)
        )
    ).one_or_none() or (
        await session.scalars(
            select(TeamRepository).where(
                func.lower(TeamRepository.full_name) == event.repo_full_name.lower()
            )
        )
    ).one_or_none()
    if repo is None:
        log.info("github.member_event_ignored", reason="not a team repository")
        return
    row = (
        await session.scalars(
            select(TeamRepoCollaborator)
            .where(
                TeamRepoCollaborator.repository_id == repo.id,
                TeamRepoCollaborator.github_user_id == event.user_id,
            )
            .with_for_update()
        )
    ).one_or_none()
    if row is None:
        log.info("github.member_event_ignored", reason="not invited by us", kind=event.kind)
        return
    now = datetime.now(UTC)
    if event.kind == "accepted":
        if row.status == CollaboratorStatus.REMOVING.value:
            return  # they left the team meanwhile; the sync takes the access away
        row.status = CollaboratorStatus.ACCEPTED.value
        row.accepted_at = row.accepted_at or now
        row.accepted_login = event.user_login
        row.github_login = event.user_login
        row.invitation_id = None
        row.last_error = None
        action = "team_repository.invite_accepted"
    elif event.kind == "removed":
        if row.status == CollaboratorStatus.REMOVING.value:
            await session.delete(row)
            action = "team_repository.access_removed"
        else:
            row.status = CollaboratorStatus.REMOVED_ON_GITHUB.value
            row.auto_invite = False
            row.invitation_id = None
            row.last_error = "Their access was removed on GitHub by an organisation owner."
            action = "team_repository.removed_on_github"
    else:
        log.info("github.member_permission_changed", github_user_id=event.user_id)
        return
    await audit.record(
        session,
        actor=GITHUB,
        action=action,
        target_type="user",
        target_id=row.user_id,
        event_id=repo.event_id,
        team_id=repo.team_id,
        details={"github_user_id": event.user_id, "repository": repo.full_name},
    )
