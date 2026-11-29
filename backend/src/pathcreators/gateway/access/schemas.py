"""Request and response bodies for suspending and restoring AI access (GW-08)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.gateway.access.models import REASON_MAX_LENGTH
from pathcreators.gateway.access.suspensions import (
    EventAccess,
    MemberAccess,
    OffTeamSuspension,
    SuspensionInfo,
    TeamAccess,
)


class SuspendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(
        default=None,
        max_length=REASON_MAX_LENGTH * 2,
        description="Optional. Visible to the event's managers only, never sent to the builder "
        "and never copied to the audit log; deleted when the suspension is lifted or the "
        "account is deleted",
    )


class SuspensionOut(BaseModel):
    suspended_at: datetime
    suspended_by_name: str | None = Field(description="Null if that account was deleted")
    reason: str | None

    @classmethod
    def of(cls, info: SuspensionInfo | None) -> SuspensionOut | None:
        if info is None:
            return None
        return cls(
            suspended_at=info.suspended_at,
            suspended_by_name=info.suspended_by_name,
            reason=info.reason,
        )


class MemberAccessOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: str = Field(description="leader or member")
    is_builder: bool = Field(description="Uses Claude Code (only builders get AI access)")
    suspension: SuspensionOut | None = Field(description="Set while their AI access is paused")

    @classmethod
    def of(cls, member: MemberAccess) -> MemberAccessOut:
        return cls(
            user_id=member.user_id,
            display_name=member.display_name,
            role=member.role,
            is_builder=member.is_builder,
            suspension=SuspensionOut.of(member.suspension),
        )


class TeamAccessOut(BaseModel):
    team_id: uuid.UUID
    name: str
    status: str
    suspension: SuspensionOut | None = Field(description="Set while the whole team is paused")
    members: list[MemberAccessOut]

    @classmethod
    def of(cls, team: TeamAccess) -> TeamAccessOut:
        return cls(
            team_id=team.team_id,
            name=team.name,
            status=team.status,
            suspension=SuspensionOut.of(team.suspension),
            members=[MemberAccessOut.of(m) for m in team.members],
        )


class OffTeamSuspensionOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    team_id: uuid.UUID = Field(description="The team they were on when suspended")
    suspension: SuspensionOut

    @classmethod
    def of(cls, item: OffTeamSuspension) -> OffTeamSuspensionOut:
        out = SuspensionOut.of(item.suspension)
        assert out is not None  # noqa: S101 - always set here
        return cls(
            user_id=item.user_id,
            display_name=item.display_name,
            team_id=item.team_id,
            suspension=out,
        )


class EventAccessOut(BaseModel):
    """Who can use AI at this event right now, as far as suspensions go (GW-08)."""

    event_id: uuid.UUID
    teams: list[TeamAccessOut]
    off_team: list[OffTeamSuspensionOut] = Field(
        description="Suspended people who are on no team of the event right now (they left); "
        "their suspension still applies if they join a team again"
    )

    @classmethod
    def of(cls, event_id: uuid.UUID, access: EventAccess) -> EventAccessOut:
        return cls(
            event_id=event_id,
            teams=[TeamAccessOut.of(t) for t in access.teams],
            off_team=[OffTeamSuspensionOut.of(o) for o in access.off_team],
        )


class AccessChangeOut(BaseModel):
    changed: bool = Field(description="False if it already was that way (nothing was written)")
    access: EventAccessOut = Field(description="The event's access as it now stands")
