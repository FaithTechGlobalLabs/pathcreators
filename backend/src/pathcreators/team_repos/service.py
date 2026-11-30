"""The team repository as the API sees it (GIT-01 … GIT-03, GIT-05, TBX-01).

* ``overview``: what the team page shows. Members of the team, the event's managers and
  admins may read it; anyone else gets "not found".
* ``request_creation``: the leader's **Create repository** (or a manager's, on the team's
  behalf, from the console: ``on_behalf``). Reserves the name and asks the
  orchestrator for the ``repository`` part (``service.request_part``): the environment goes
  from ``AwaitingRepo`` to ``CreatingRepo`` and the worker does the GitHub work (``sync.py``).
  After a failure the same call tries again. Audited.
* ``resend``: "Resend invite" for one member (the leader, an event manager, or the member
  themselves from Creator or the team page), at most
  ``team_repo_resends_per_day`` per member per 24 hours. It asks GitHub inline (the person is
  waiting for the answer), under the team's lock and with no database transaction open.
  Audited.

The API holds no cluster credentials, and never needs them here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import MemberRole, Membership, Team, TeamStatus
from pathcreators.domain.teams.service import membership_of
from pathcreators.domain.users.roles import Role
from pathcreators.integrations.github import (
    CollaboratorLimitError,
    GitHubClient,
    GitHubError,
    GitHubUnavailableError,
)
from pathcreators.orchestrator.framework import service as environments
from pathcreators.orchestrator.framework.service import EnvironmentRequestError
from pathcreators.orchestrator.state.machine import EnvState, PartState
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from pathcreators.team_repos.models import (
    ENVIRONMENTS_UNAVAILABLE,
    SCOPE_REPOSITORY,
    CollaboratorStatus,
    TeamRepoCollaborator,
    TeamRepository,
)
from pathcreators.team_repos.names import RepoNameError, clean_name, suggest_name
from pathcreators.team_repos.queries import (
    MemberAccount,
    collaborators_of,
    member_accounts,
    repository_of,
    team_lock,
)
from pathcreators.team_repos.schemas import (
    InviteStatus,
    MemberInviteOut,
    MissingUsernameOut,
    RepositoryOut,
    Stage,
    TeamRepositoryOut,
)
from pathcreators.team_repos.settings import TeamRepoSettings

log = structlog.get_logger(__name__)

PART = "repository"
RESEND_WINDOW = timedelta(hours=24)
READY_STAGES = (EnvState.READY, EnvState.ACTIVE, EnvState.CLOSED, EnvState.ARCHIVED)
RESENDABLE: frozenset[InviteStatus] = frozenset(
    {"not_invited", "pending", "expired", "failed", "removed_on_github"}
)
"""Not ``account_gone``: there is no account to invite until they give another username."""


ROW_STATUS: dict[CollaboratorStatus, InviteStatus] = {
    CollaboratorStatus.PENDING: "pending",
    CollaboratorStatus.ACCEPTED: "accepted",
    CollaboratorStatus.EXPIRED: "expired",
    CollaboratorStatus.FAILED: "failed",
    CollaboratorStatus.REMOVED_ON_GITHUB: "removed_on_github",
    CollaboratorStatus.REMOVING: "removing",
    CollaboratorStatus.REMOVAL_FAILED: "removing",
    CollaboratorStatus.ACCOUNT_GONE: "account_gone",
}


class Requester(Protocol):
    """Who is asking: a web session's ``Principal``, or a builder token (``TokenHolder``)."""

    @property
    def user_id(self) -> uuid.UUID: ...

    async def has_event_role(self, db: AsyncSession, event_id: uuid.UUID, *roles: Role) -> bool: ...


@dataclass(frozen=True)
class TokenHolder:
    """A builder token's owner, asking from Creator. A token carries no event roles: it
    reaches only what its owner may do as a member of the token's team."""

    user_id: uuid.UUID

    async def has_event_role(self, db: AsyncSession, event_id: uuid.UUID, *roles: Role) -> bool:
        return False


class TeamRepoError(Exception):
    """A request that can't be done; ``code`` and ``message`` go to the API."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _not_found() -> TeamRepoError:
    return TeamRepoError("not_found", "We can't find that team.", 404)


@dataclass(frozen=True)
class Access:
    team: Team
    event: Event
    membership: Membership | None
    manager: bool

    @property
    def leader(self) -> bool:
        return self.membership is not None and self.membership.role == MemberRole.LEADER.value


async def access(db: AsyncSession, team_id: uuid.UUID, user: Requester) -> Access:
    """Who is asking. Members, the event's managers and admins see the team; anyone else gets
    the same "not found" as for a team that doesn't exist."""
    team = await db.get(Team, team_id)
    if team is None:
        raise _not_found()
    event = await db.get(Event, team.event_id)
    assert event is not None  # noqa: S101 - foreign key
    membership = await membership_of(db, team.id, user.user_id)
    manager = await user.has_event_role(db, team.event_id, Role.EVENT_MANAGER)
    if membership is None and not manager:
        raise _not_found()
    return Access(team, event, membership, manager)


def stage_of(
    team: Team, env: TeamEnvironment | None, parts: dict[str, TeamEnvironmentPart]
) -> Stage:
    if team.status != TeamStatus.APPROVED.value or (
        env is not None and env.state == EnvState.REMOVING.value
    ):
        return "not_approved"
    if env is None:
        return "waiting_for_environment"
    state = EnvState(env.state)
    if state is EnvState.AWAITING_REPO:
        return "can_create"
    if state is EnvState.CREATING_REPO:
        return "creating"
    if state in READY_STAGES:
        return "ready"
    repo_part = parts.get(PART)
    if state is EnvState.FAILED and repo_part and repo_part.state == PartState.FAILED.value:
        return "failed"
    if state is EnvState.PROVISIONING and repo_part is not None:
        return "creating"  # asked again after a failure
    return "waiting_for_environment"


def _resends_left(row: TeamRepoCollaborator | None, limit: int, now: datetime) -> int:
    if row is None or row.resend_window_started_at is None:
        return limit
    if now - row.resend_window_started_at >= RESEND_WINDOW:
        return limit
    return max(0, limit - row.resend_count)


def _status(member: MemberAccount, row: TeamRepoCollaborator | None) -> InviteStatus:
    if not member.invitable:
        return "username_unconfirmed" if member.github_login else "no_username"
    if row is None:
        return "not_invited"
    return ROW_STATUS[CollaboratorStatus(row.status)]


async def overview(
    db: AsyncSession, team_id: uuid.UUID, user: Requester, *, settings: TeamRepoSettings
) -> TeamRepositoryOut:
    who = await access(db, team_id, user)
    env = await environments.environment_of(db, team_id)
    parts = await environments.parts_of(db, env.id) if env is not None else {}
    repo = await repository_of(db, team_id)
    members = await member_accounts(db, team_id)
    rows = {r.github_user_id: r for r in await collaborators_of(db, repo.id)} if repo else {}
    stage = stage_of(who.team, env, parts)
    now = datetime.now(UTC)
    may_resend_any = (who.leader or who.manager) and stage == "ready"
    limit = settings.team_repo_resends_per_day

    out_members = []
    for m in members:
        row = rows.get(m.github_user_id) if m.invitable and m.github_user_id else None
        status = _status(m, row)
        out_members.append(
            MemberInviteOut(
                user_id=m.user_id,
                display_name=m.display_name,
                is_leader=m.is_leader,
                is_builder=m.is_builder,
                github_login=(row.github_login if row else None) or m.github_login,
                status=status,
                invited_at=row.invited_at if row else None,
                accepted_at=row.accepted_at if row else None,
                accepted_login=row.accepted_login if row else None,
                error=row.last_error if row else None,
                can_resend=(may_resend_any or (stage == "ready" and m.user_id == user.user_id))
                and status in RESENDABLE
                and _resends_left(row, limit, now) > 0,
            )
        )
    missing = [
        MissingUsernameOut(
            user_id=m.user_id,
            display_name=m.display_name,
            reason="unconfirmed" if m.github_login else "missing",
        )
        for m in members
        if m.is_builder and not m.invitable
    ]
    repo_part = parts.get(PART)
    return TeamRepositoryOut(
        team_id=team_id,
        stage=stage,
        environment_state=env.state if env else None,
        can_create=who.leader and stage in ("can_create", "failed"),
        suggested_name=(
            repo.name
            if repo
            else suggest_name(
                event_name=who.event.name, team_name=who.team.name, team_id=who.team.id
            )
        ),
        repository=(
            RepositoryOut(name=repo.name, full_name=repo.full_name, url=repo.html_url)
            if repo is not None and repo.github_id is not None
            else None
        ),
        error=repo_part.last_error if stage == "failed" and repo_part else None,
        missing_usernames=missing,
        members=out_members,
        resends_per_day=limit,
        orphaned_repository=repo.orphaned_full_name if repo and who.manager else None,
        deploy_secret_warning=(
            ENVIRONMENTS_UNAVAILABLE
            if repo and who.manager and repo.deploy_secret_scope == SCOPE_REPOSITORY
            else None
        ),
    )


async def request_creation(
    db: AsyncSession,
    team_id: uuid.UUID,
    user: Requester,
    raw_name: str,
    *,
    template: str,
    on_behalf: uuid.UUID | None = None,
) -> None:
    """Reserve the name and ask for the repository. Commits (or raises ``TeamRepoError``).

    The leader asks from the team page. ``on_behalf`` is set (to the manager's own user id)
    when a manager of the team's event, or an admin, asks from the console for the team
    (OPS-02): the same rules apply, and the audit entry says ``on_behalf: true``."""
    who = await access(db, team_id, user)
    if on_behalf is not None:
        if on_behalf != user.user_id or not who.manager:
            # A member who isn't a manager: same answer as for a team that doesn't exist.
            raise _not_found()
        subject = who.team.name
    else:
        if not who.leader:
            raise TeamRepoError(
                "leader_only", "Only the team leader can create the team's repository.", 403
            )
        subject = "Your team"
    try:
        name = clean_name(raw_name, reserved=frozenset({template.lower()}))
    except RepoNameError as exc:
        raise TeamRepoError("invalid_name", str(exc), 422) from None
    env = await environments.environment_of(db, team_id)
    parts = await environments.parts_of(db, env.id) if env is not None else {}
    stage = stage_of(who.team, env, parts)
    if stage == "not_approved":
        raise TeamRepoError(
            "team_not_approved", f"{subject} needs to be approved before it gets a repository."
        )
    if stage == "waiting_for_environment":
        try:  # scheduled for the provisioning lead time (E13.S2): say when
            await environments.check_not_scheduled(db, team_id)
        except EnvironmentRequestError as exc:
            raise TeamRepoError(exc.code, exc.message, exc.status) from None
        raise TeamRepoError(
            "not_ready",
            f"{_possessive(subject)} hosting space and database are still being set up. The"
            " button works as soon as they are ready.",
        )
    if stage in ("creating", "ready"):
        raise _already_requested(subject)
    now = datetime.now(UTC)
    repo = await repository_of(db, team_id)
    if repo is None:
        repo = TeamRepository(
            team_id=team_id,
            event_id=who.team.event_id,
            name=name,
            requested_by_user_id=user.user_id,
            requested_at=now,
        )
        db.add(repo)
    elif repo.github_id is None:  # not on GitHub yet: the name may still change
        repo.name = name
        repo.requested_by_user_id = user.user_id
        repo.requested_at = now
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        if await repository_of(db, team_id) is not None:
            # Someone else on this team (the leader, or a manager) asked at the same moment.
            raise _already_requested(subject) from None
        raise TeamRepoError(
            "name_taken",
            f"Another team already has a repository called {name}. Pick another name.",
        ) from None
    details: dict[str, object] = {"name": repo.name}
    if on_behalf is not None:
        details["on_behalf"] = True
    await audit.record(
        db,
        actor=audit.Actor.user(user.user_id),
        action="team_repository.requested",
        target_type="team_repository",
        target_id=repo.id,
        event_id=who.team.event_id,
        team_id=team_id,
        details=details,
    )
    try:
        await environments.request_part(
            db,
            team_id,
            PART,
            actor=audit.Actor.user(user.user_id),
            details={"name": repo.name},
        )
    except EnvironmentRequestError as exc:
        await db.rollback()
        raise TeamRepoError(exc.code, exc.message, exc.status) from None


def _possessive(subject: str) -> str:
    return "Your team's" if subject == "Your team" else f"{subject}'s"


def _already_requested(subject: str) -> TeamRepoError:
    return TeamRepoError(
        "already_requested", f"{_possessive(subject)} repository has already been asked for."
    )


@dataclass(frozen=True)
class _ResendPlan:
    repo_id: uuid.UUID
    repo_name: str
    event_id: uuid.UUID
    github_user_id: int
    invitation_id: int | None


async def resend(
    database: Database,
    github: GitHubClient,
    team_id: uuid.UUID,
    member_user_id: uuid.UUID,
    user: Requester,
    *,
    settings: TeamRepoSettings,
) -> None:
    """Withdraw the member's open or expired invitation and send a fresh one."""
    now = datetime.now(UTC)
    async with database.session() as db:  # refuse early without taking the lock
        await _plan_resend(db, team_id, member_user_id, user, settings, now)
    async with team_lock(database, team_id) as got:
        if not got:
            raise TeamRepoError(
                "busy", "The team's repository is being updated right now. Try again in a minute."
            )
        # Read again under the lock: two resends at once can't both pass the daily limit.
        async with database.session() as db:
            plan = await _plan_resend(db, team_id, member_user_id, user, settings, now)
        try:
            account = await github.get_user_by_id(plan.github_user_id)
            if account is None:
                raise TeamRepoError(
                    "account_gone",
                    "That GitHub account no longer exists. Ask them to add their username "
                    "again in their intake.",
                )
            if plan.invitation_id is not None:
                await github.cancel_invitation(plan.repo_name, plan.invitation_id)
            for inv in await github.list_invitations(plan.repo_name):
                if inv.invitee_id == plan.github_user_id:
                    await github.cancel_invitation(plan.repo_name, inv.id)
            result = await github.invite_collaborator(
                plan.repo_name, account.login, permission="push"
            )
        except CollaboratorLimitError:
            raise TeamRepoError(
                "github_limit",
                "GitHub limits how many invitations one repository can send in a day. Try "
                "again tomorrow, or ask your event manager.",
            ) from None
        except GitHubUnavailableError:
            raise TeamRepoError(
                "github_unavailable",
                "GitHub didn't answer just now. Try again in a few minutes.",
                503,
            ) from None
        except GitHubError as exc:
            log.warning("team_repos.resend_refused", status=exc.status)
            raise TeamRepoError(
                "github_refused",
                "GitHub refused the invitation. Ask your event manager for help.",
                502,
            ) from None
        async with database.session() as db:
            row = await _row(db, plan.repo_id, plan.github_user_id)
            if row is None:
                row = TeamRepoCollaborator(
                    repository_id=plan.repo_id,
                    github_user_id=plan.github_user_id,
                    resend_count=0,
                )
                db.add(row)
            if row.resend_window_started_at is None or (
                now - row.resend_window_started_at >= RESEND_WINDOW
            ):
                row.resend_window_started_at = now
                row.resend_count = 0
            row.resend_count += 1
            row.user_id = member_user_id
            row.github_login = account.login
            accepted = result.status == "already_collaborator"
            row.status = (
                CollaboratorStatus.ACCEPTED.value if accepted else CollaboratorStatus.PENDING.value
            )
            row.invitation_id = result.invitation_id
            row.invited_at = now
            row.auto_invite = True
            row.last_error = None
            if accepted:
                row.accepted_at = row.accepted_at or now
                row.accepted_login = row.accepted_login or account.login
            await audit.record(
                db,
                actor=audit.Actor.user(user.user_id),
                action="team_repository.invite_resent",
                target_type="user",
                target_id=member_user_id,
                event_id=plan.event_id,
                team_id=team_id,
                details={"github_user_id": plan.github_user_id, "status": row.status},
            )
            await db.commit()


async def _row(
    db: AsyncSession, repo_id: uuid.UUID, github_user_id: int
) -> TeamRepoCollaborator | None:
    for row in await collaborators_of(db, repo_id):
        if row.github_user_id == github_user_id:
            return row
    return None


async def _plan_resend(
    db: AsyncSession,
    team_id: uuid.UUID,
    member_user_id: uuid.UUID,
    user: Requester,
    settings: TeamRepoSettings,
    now: datetime,
) -> _ResendPlan:
    who = await access(db, team_id, user)
    if not (who.leader or who.manager or member_user_id == user.user_id):
        raise TeamRepoError(
            "leader_only",
            "Only the team leader or an event manager can resend someone else's invitation.",
            403,
        )
    env = await environments.environment_of(db, team_id)
    repo = await repository_of(db, team_id)
    parts = await environments.parts_of(db, env.id) if env is not None else {}
    if stage_of(who.team, env, parts) != "ready" or repo is None or repo.github_id is None:
        raise TeamRepoError("not_ready", "The team's repository isn't ready yet.")
    members = await member_accounts(db, team_id)
    member = next((m for m in members if m.user_id == member_user_id), None)
    if member is None:
        raise TeamRepoError("not_a_member", "That person isn't on the team.", 404)
    if not member.invitable or member.github_user_id is None:
        raise TeamRepoError(
            "no_verified_username",
            "They need to add their GitHub username in their intake first. They are invited "
            "automatically as soon as they do.",
        )
    row = await _row(db, repo.id, member.github_user_id)
    if row is not None and row.status == CollaboratorStatus.ACCEPTED.value:
        raise TeamRepoError("already_accepted", "They have already joined the repository.")
    if row is not None and row.status in (
        CollaboratorStatus.REMOVING.value,
        CollaboratorStatus.REMOVAL_FAILED.value,
    ):
        raise TeamRepoError("not_a_member", "That person is leaving the team.")
    if row is not None and row.status == CollaboratorStatus.ACCOUNT_GONE.value:
        raise TeamRepoError(
            "account_gone",
            "That GitHub account no longer exists. Ask them to add their current GitHub "
            "username in their intake.",
        )
    if _resends_left(row, settings.team_repo_resends_per_day, now) <= 0:
        raise TeamRepoError(
            "resend_limit",
            f"You can resend an invitation {settings.team_repo_resends_per_day} times a day. "
            "Try again tomorrow.",
            429,
        )
    return _ResendPlan(
        repo_id=repo.id,
        repo_name=repo.name,
        event_id=who.team.event_id,
        github_user_id=member.github_user_id,
        invitation_id=row.invitation_id if row else None,
    )
