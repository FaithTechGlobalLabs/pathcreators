"""Work out a member's readiness checklist (E11.S1, TBX-05).

``readiness`` reads what the other features already know, through their own services, so the
checklist always agrees with the sections it links to:

* the intake (``domain.intake``): complete or not, and the GitHub username's state;
* the repository and everyone's invitation (``team_repos.service.overview``), which also gives
  the hosting space's state;
* the deploys (``deployments.service.team_deployments``);
* a live builder token for this person on this team (``security.device``): Creator is installed
  and signed in.

``checklist`` turns those facts into items. It is pure, so every stage is unit-tested without
a database. Only the team's members get a checklist; anyone else (event managers included) gets
the same "not found" as for a team that doesn't exist.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.deployments.schemas import PageState
from pathcreators.deployments.service import team_deployments
from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.devices import device_matrix
from pathcreators.domain.intake.github import GitHubState, github_state
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.intake.service import IntakeStatus, status_of
from pathcreators.domain.teams.models import MemberRole, Team, TeamStatus
from pathcreators.domain.teams.service import membership_of
from pathcreators.orchestrator.state.machine import EnvState
from pathcreators.security.auth.roles import Principal
from pathcreators.security.device.models import BuilderToken
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.settings import get_settings
from pathcreators.team_readiness.schemas import (
    Environment,
    ItemKey,
    ReadinessItemOut,
    TeamReadinessOut,
)
from pathcreators.team_repos.schemas import InviteStatus, Stage
from pathcreators.team_repos.service import overview
from pathcreators.team_repos.settings import TeamRepoSettings

ACTIONABLE = ("todo", "problem")

ENVIRONMENT: dict[EnvState, Environment] = {
    EnvState.APPROVED: "waiting",
    EnvState.PROVISIONING: "setting_up",
    EnvState.AWAITING_REPO: "ready",
    EnvState.CREATING_REPO: "ready",
    EnvState.READY: "ready",
    EnvState.ACTIVE: "ready",
    EnvState.FAILED: "problem",
    EnvState.CLOSED: "closed",
    EnvState.ARCHIVED: "closed",
    EnvState.REMOVING: "closed",
}


class ReadinessError(Exception):
    def __init__(self, code: str, message: str, status: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Facts:
    """Everything the checklist depends on, already read."""

    team_status: str
    is_builder: bool
    is_leader: bool
    intake: IntakeStatus
    github: GitHubState | None
    environment_state: str | None
    stage: Stage
    my_invite: InviteStatus | None
    signed_in: bool
    deploy_state: PageState
    ever_live: bool
    can_resend: bool = True
    """Whether a new invitation can still be sent today (GitHub limits them per member)."""
    event_over: bool = False
    """The event has ended."""


def _item(key: ItemKey, status: str, reason: str) -> ReadinessItemOut:
    return ReadinessItemOut.model_validate({"key": key, "status": status, "reason": reason})


def environment_of(
    team_status: str, environment_state: str | None, *, event_over: bool = False
) -> Environment:
    if event_over or team_status == TeamStatus.WITHDRAWN.value:
        return "closed"
    if team_status != TeamStatus.APPROVED.value:
        return "not_approved"
    if environment_state is None:
        return "waiting"
    return ENVIRONMENT[EnvState(environment_state)]


def _intake(f: Facts) -> ReadinessItemOut:
    if f.intake is IntakeStatus.COMPLETE:
        return _item("intake", "done", "complete")
    return _item("intake", "todo", f.intake.value)


def _github(f: Facts) -> ReadinessItemOut:
    if f.github is GitHubState.VERIFIED:
        return _item("github", "done", "verified")
    if f.github is None:
        return _item("github", "todo", "missing")
    return _item("github", "todo", "unverified")


def _repository(f: Facts) -> ReadinessItemOut:
    stage = f.stage
    if stage == "ready":
        return _item("repository", "done", "ready")
    if stage == "can_create":
        return _item("repository", "todo" if f.is_leader else "waiting", "can_create")
    if stage == "failed":
        return _item("repository", "problem" if f.is_leader else "waiting", "failed")
    return _item("repository", "waiting", stage)


INVITE_TODO: frozenset[InviteStatus] = frozenset(
    {"pending", "expired", "failed", "removed_on_github", "account_gone"}
)
"""Invitation states the builder can act on: accept it, send a new one, or (account gone)
give another username."""

RESEND_TO_FIX: frozenset[InviteStatus] = frozenset({"expired", "failed", "removed_on_github"})
"""States only a new invitation fixes: when today's are used up, the builder asks the leader."""


def _invite(f: Facts) -> ReadinessItemOut:
    if f.stage != "ready":
        return _item("invite", "waiting", "no_repository")
    status = f.my_invite
    if status == "accepted":
        return _item("invite", "done", "accepted")
    if status is None or status in ("no_username", "username_unconfirmed"):
        return _item("invite", "waiting", "needs_github")
    if status in RESEND_TO_FIX and not f.can_resend:
        return _item("invite", "todo", "resend_limit")  # ask the leader
    if status in INVITE_TODO:
        problem = status in ("failed", "removed_on_github", "account_gone")
        return _item("invite", "problem" if problem else "todo", status)
    return _item("invite", "waiting", status)  # not_invited, removing


def _creator(f: Facts) -> ReadinessItemOut:
    if f.signed_in:
        return _item("creator", "done", "signed_in")
    if f.team_status != TeamStatus.APPROVED.value:
        return _item("creator", "waiting", "not_approved")
    return _item("creator", "todo", "not_signed_in")


def _deploy(f: Facts) -> ReadinessItemOut:
    if f.ever_live:
        return _item("deploy", "done", "live")
    if f.team_status != TeamStatus.APPROVED.value:
        return _item("deploy", "waiting", "not_approved")
    if f.deploy_state == "deploying":
        return _item("deploy", "waiting", "deploying")
    if f.deploy_state == "failed":
        return _item("deploy", "problem" if f.is_builder else "waiting", "failed")
    if f.stage != "ready":
        return _item("deploy", "waiting", "no_repository")
    if f.deploy_state == "no_address":
        return _item("deploy", "waiting", "no_address")
    return _item("deploy", "todo" if f.is_builder else "waiting", "never_deployed")


def checklist(team_id: uuid.UUID, f: Facts) -> TeamReadinessOut:
    """The items, role-aware: participants don't get the builder-only ones."""
    items = [_intake(f)]
    if f.is_builder:
        items.append(_github(f))
    items.append(_repository(f))
    if f.is_builder:
        items += [_invite(f), _creator(f)]
    items.append(_deploy(f))
    environment = environment_of(f.team_status, f.environment_state, event_over=f.event_over)
    if environment == "closed":
        # After the event nothing is left to do: what's done stays done, the rest has ended.
        items = [i if i.status == "done" else _item(i.key, "waiting", "event_ended") for i in items]
    next_step = next((i.key for i in items if i.status in ACTIONABLE), None)
    return TeamReadinessOut(
        team_id=team_id,
        role="builder" if f.is_builder else "participant",
        is_leader=f.is_leader,
        environment=environment,
        items=items,
        next_step=next_step,
        done=sum(1 for i in items if i.status == "done"),
        total=len(items),
    )


async def _signed_in(
    db: AsyncSession, team: Team, user_id: uuid.UUID, now: datetime, settings: DeviceAuthSettings
) -> bool:
    """A builder token that works now: the same rules as ``lookup.find_live_token``, without
    the token (not revoked, before its hard cap and before the event's window closes plus the
    grace period)."""
    window_closes_at = await db.scalar(
        select(Event.window_closes_at).where(Event.id == team.event_id)
    )
    if window_closes_at is None or window_closes_at + settings.grace() <= now:
        return False
    found = await db.scalar(
        select(
            exists().where(
                BuilderToken.user_id == user_id,
                BuilderToken.team_id == team.id,
                BuilderToken.revoked_at.is_(None),
                BuilderToken.expires_at > now,
            )
        )
    )
    return bool(found)


async def _event_over(db: AsyncSession, team: Team, now: datetime) -> bool:
    ends_at = await db.scalar(select(Event.ends_at).where(Event.id == team.event_id))
    return ends_at is not None and ends_at <= now


async def readiness(
    db: AsyncSession, team_id: uuid.UUID, user: Principal, *, now: datetime
) -> TeamReadinessOut:
    team = await db.get(Team, team_id)
    membership = await membership_of(db, team_id, user.user_id) if team is not None else None
    if team is None or membership is None:
        raise ReadinessError("not_found", "We can't find that team.", 404)

    intake = await db.scalar(select(Intake).where(Intake.membership_id == membership.id))
    repo = await overview(db, team_id, user, settings=get_settings(TeamRepoSettings))
    deploys = await team_deployments(
        db, team_id, user, settings=get_settings(DeploymentSettings), now=now
    )
    me = next((m for m in repo.members if m.user_id == user.user_id), None)
    facts = Facts(
        team_status=team.status,
        is_builder=membership.is_builder,
        is_leader=membership.role == MemberRole.LEADER.value,
        intake=status_of(intake, is_builder=membership.is_builder, matrix=device_matrix()),
        github=github_state(intake) if intake is not None else None,
        environment_state=repo.environment_state,
        stage=repo.stage,
        my_invite=me.status if me is not None else None,
        signed_in=membership.is_builder
        and await _signed_in(db, team, user.user_id, now, get_settings(DeviceAuthSettings)),
        deploy_state=deploys.state,
        ever_live=deploys.live is not None,
        can_resend=me.can_resend if me is not None else True,
        event_over=await _event_over(db, team, now),
    )
    return checklist(team_id, facts)
