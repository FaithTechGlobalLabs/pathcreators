"""Request and response bodies for /api/teams."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.approval import EventTeamRow
from pathcreators.domain.teams.models import (
    DECISION_REASON_MAX_LENGTH,
    TEAM_NAME_MAX_LENGTH,
    InviteKind,
    MemberRole,
    TeamInvite,
    TeamStatus,
)
from pathcreators.domain.teams.service import MemberView, OpenEvent

TOKEN_MAX_LENGTH = 128


class EventBriefOut(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str
    starts_at: datetime
    ends_at: datetime
    max_team_size: int

    @classmethod
    def of(cls, event: Event) -> EventBriefOut:
        return cls(
            id=event.id,
            name=event.name,
            timezone=event.timezone,
            starts_at=event.starts_at,
            ends_at=event.ends_at,
            max_team_size=event.max_team_size,
        )


class OpenEventOut(BaseModel):
    """An event still open for registration."""

    event: EventBriefOut
    max_teams: int
    teams: int = Field(description="Teams registered so far (withdrawn ones don't count)")
    full: bool = Field(description="No room for another team")
    my_team_id: uuid.UUID | None = Field(description="Your team at this event, if you have one")

    @classmethod
    def of(cls, row: OpenEvent) -> OpenEventOut:
        return cls(
            event=EventBriefOut.of(row.event),
            max_teams=row.event.max_teams,
            teams=row.teams,
            full=row.approved >= row.event.max_teams,
            my_team_id=row.my_team_id,
        )


class TeamIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: uuid.UUID
    # Checked again, with friendlier words, by the service.
    name: str = Field(max_length=TEAM_NAME_MAX_LENGTH * 2)
    is_builder: bool = Field(
        default=False, description="Whether the leader will also build with Claude Code"
    )


class MemberOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: MemberRole
    is_builder: bool
    joined_at: datetime

    @classmethod
    def of(cls, member: MemberView) -> MemberOut:
        return cls(
            user_id=member.user_id,
            display_name=member.display_name,
            role=member.role,
            is_builder=member.is_builder,
            joined_at=member.joined_at,
        )


class TeamPermissionsOut(BaseModel):
    """What the person asking may do, so the page shows only what will work. The API checks
    every action again."""

    manage: bool = Field(description="Leader actions: invite, remove, hand over, withdraw")
    edit_own_flag: bool
    leave: bool
    changes_open: bool = Field(description="Registration is open (the event hasn't started)")


class TeamOut(BaseModel):
    id: uuid.UUID
    name: str
    status: TeamStatus
    event: EventBriefOut
    leader_user_id: uuid.UUID
    members: list[MemberOut]
    my_user_id: uuid.UUID
    my_role: Literal["leader", "member", "viewer"] = Field(
        description="`viewer`: an event manager or admin who isn't on the team"
    )
    permissions: TeamPermissionsOut
    created_at: datetime
    withdrawn_at: datetime | None
    decided_at: datetime | None = Field(
        default=None, description="When the team was last approved or rejected"
    )
    decision_reason: str | None = Field(
        default=None,
        description="The event manager's reason (always set for a rejected team)",
    )


class TeamSummaryOut(BaseModel):
    """A team you're on, for the list of your teams."""

    id: uuid.UUID
    name: str
    status: TeamStatus
    event: EventBriefOut
    my_role: MemberRole


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=320)


class InviteOut(BaseModel):
    """An open email invite. Only the leader sees these, and they typed the address."""

    id: uuid.UUID
    email: str
    created_at: datetime
    expires_at: AwareDatetime

    @classmethod
    def of(cls, invite: TeamInvite) -> InviteOut:
        return cls(
            id=invite.id,
            email=invite.email or "",
            created_at=invite.created_at,
            expires_at=invite.expires_at,
        )


class JoinLinkOut(BaseModel):
    """The team's join link. ``url`` is only present right after it is made: we keep a hash,
    never the link itself."""

    id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    expired: bool
    url: str | None = None


class InvitesOut(BaseModel):
    invites: list[InviteOut]
    join_link: JoinLinkOut | None


class TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=TOKEN_MAX_LENGTH)


class InvitePreviewOut(BaseModel):
    """What an invite is for. Shown on the join page, before and after sign-in."""

    kind: InviteKind
    team_name: str
    leader_name: str
    event: EventBriefOut
    members: int
    full: bool
    sent_to: str | None = Field(
        description="Email invites: the address it was sent to, masked (m***@example.org)"
    )
    expires_at: datetime = Field(description="When the invite stops working")


class AcceptOut(BaseModel):
    team_id: uuid.UUID
    joined: bool = Field(description="False if you were already on the team")


class ManagerRemovalIn(BaseModel):
    """An event manager takes someone off a team (E14.S6 R-15). The reason goes in the audit
    log."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(max_length=DECISION_REASON_MAX_LENGTH * 2)


class ManagerRemovalOut(BaseModel):
    team_id: uuid.UUID
    user_id: uuid.UUID
    was_builder: bool = Field(
        description="Their builder tokens for this team are being revoked, and their "
        "repository access removed, by the outbox (seconds)"
    )


class MemberRemovedOut(BaseModel):
    team_id: uuid.UUID
    user_id: uuid.UUID
    join_link: JoinLinkOut | None = Field(
        description="Removing someone replaces the live join link so they can't use it to come "
        "back: the new link (with its `url`, shown only now), or null if the team had none"
    )


class MemberPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_builder: bool


class LeaderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID


# --- approval (E05.S4) ---------------------------------------------------------------------


class DecisionIn(BaseModel):
    """An approval or rejection. A rejection needs a reason; it goes to the team leader."""

    model_config = ConfigDict(extra="forbid")

    # Checked again, with friendlier words, by the service.
    reason: str | None = Field(default=None, max_length=DECISION_REASON_MAX_LENGTH * 2)


class EventTeamOut(BaseModel):
    """A team on its event's list, as an event manager sees it."""

    id: uuid.UUID
    name: str
    status: TeamStatus
    leader_name: str
    members: int
    builders: int
    created_at: datetime
    decided_at: datetime | None
    decided_by_name: str | None = Field(
        description="The event manager who decided; null when auto-approved"
    )
    auto_approved: bool
    decision_reason: str | None
    withdrawn_at: datetime | None

    @classmethod
    def of(cls, row: EventTeamRow) -> EventTeamOut:
        team = row.team
        return cls(
            id=team.id,
            name=team.name,
            status=TeamStatus(team.status),
            leader_name=row.leader_name,
            members=row.members,
            builders=row.builders,
            created_at=team.created_at,
            decided_at=team.decided_at,
            decided_by_name=row.decided_by_name,
            auto_approved=team.decided_at is not None
            and team.decided_by_user_id is None
            and team.status == TeamStatus.APPROVED.value,
            decision_reason=team.decision_reason,
            withdrawn_at=team.withdrawn_at,
        )


class EventTeamsOut(BaseModel):
    event_id: uuid.UUID
    max_teams: int
    approved: int = Field(description="Approved teams (at most max_teams)")
    pending: int
    auto_approve_teams: bool
    decisions_open: bool = Field(
        description="Teams can still be approved or rejected (the event hasn't ended)"
    )
    teams: list[EventTeamOut]
