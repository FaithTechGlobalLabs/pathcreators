"""Request and response bodies for /api/intake."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.domain.intake.devices import DeviceFamily, DeviceMatrix, DeviceOption, Support
from pathcreators.domain.intake.models import (
    DEVICE_ID_MAX_LENGTH,
    NEEDS_MAX_LENGTH,
    PROJECT_SUMMARY_MAX_LENGTH,
    Intake,
    IntakeRole,
    SkillLevel,
    TeamProject,
)
from pathcreators.domain.intake.service import IntakeStatus, MemberIntake, Viewer
from pathcreators.domain.teams.models import MemberRole


class DeviceOptionOut(BaseModel):
    id: str
    label: str
    hint: str | None
    family: DeviceFamily
    support: Support
    message: str | None = Field(description="What it means and what to do, unless supported")

    @classmethod
    def of(cls, option: DeviceOption) -> DeviceOptionOut:
        return cls(**option.model_dump())


class DevicesOut(BaseModel):
    """The supported-device matrix (D-12), in the order the intake shows it."""

    options: list[DeviceOptionOut]

    @classmethod
    def of(cls, matrix: DeviceMatrix) -> DevicesOut:
        return cls(options=[DeviceOptionOut.of(o) for o in matrix.options])


def device_out(matrix: DeviceMatrix, device_id: str | None) -> DeviceOptionOut | None:
    """The chosen device as the matrix describes it now. An id that has left the matrix reads
    as unknown, so the member is asked to pick again."""
    if device_id is None:
        return None
    option = matrix.find(device_id)
    if option is not None:
        return DeviceOptionOut.of(option)
    return DeviceOptionOut(
        id=device_id,
        label="A device that's no longer on our list",
        hint=None,
        family=DeviceFamily.UNKNOWN,
        support=Support.UNKNOWN,
        message="Our list of devices changed since you answered. Pick your device again.",
    )


class AnswersOut(BaseModel):
    """A member's answers. ``needs`` is sensitive: only the member, the leader (while the team is
    open) and the event's managers ever receive it."""

    skill_level: SkillLevel | None
    roles: list[IntakeRole]
    device: DeviceOptionOut | None
    needs: str | None
    needs_hidden: bool = Field(
        default=False,
        description="Support needs were left out because you may not see them now",
    )
    updated_at: datetime | None

    @classmethod
    def of(
        cls, intake: Intake | None, matrix: DeviceMatrix, *, show_needs: bool = True
    ) -> AnswersOut:
        if intake is None:
            return cls(skill_level=None, roles=[], device=None, needs=None, updated_at=None)
        return cls(
            skill_level=SkillLevel(intake.skill_level) if intake.skill_level else None,
            roles=[IntakeRole(r) for r in intake.roles],
            device=device_out(matrix, intake.device_os),
            needs=intake.needs if show_needs else None,
            needs_hidden=not show_needs and intake.needs is not None,
            updated_at=intake.updated_at,
        )


class MyIntakeOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    event_name: str
    event_starts_at: datetime
    event_timezone: str
    is_builder: bool
    is_leader: bool
    viewer: Viewer = Field(
        description="`manager` if you also manage this event: you may see everyone's intake"
    )
    editable: bool = Field(
        description="False once the event has started, or while the team isn't pending or approved"
    )
    closed_because: Literal["team_not_open", "event_started"] | None = Field(
        description="Why answers can't change, when `editable` is false"
    )
    status: IntakeStatus
    missing: list[str] = Field(description="Required answers still missing, by field name")
    answers: AnswersOut


class IntakePatch(BaseModel):
    """Save-as-you-go: send only the answers you're changing. ``null`` clears one."""

    model_config = ConfigDict(extra="forbid")

    skill_level: SkillLevel | None = None
    roles: list[IntakeRole] | None = Field(default=None, max_length=len(IntakeRole))
    device_os: str | None = Field(default=None, max_length=DEVICE_ID_MAX_LENGTH)
    needs: str | None = Field(
        default=None,
        description=f"Up to {NEEDS_MAX_LENGTH} characters (checked by the service, which answers "
        "`needs_too_long` with plain words)",
    )


class MemberIntakeOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: MemberRole
    is_builder: bool
    status: IntakeStatus
    missing: list[str]
    answers: AnswersOut


class StatusCountsOut(BaseModel):
    complete: int
    in_progress: int
    not_started: int
    device_flags: int = Field(description="Members whose device is unsupported or unknown")


class TeamIntakesOut(BaseModel):
    """Every member's intake (leader and event managers only)."""

    team_id: uuid.UUID
    viewer: Viewer
    needs_visible: bool = Field(
        description="False for the leader while the team isn't pending or approved: support "
        "needs are then for the event's managers only"
    )
    members: list[MemberIntakeOut]
    counts: StatusCountsOut


def member_intake_out(
    row: MemberIntake,
    matrix: DeviceMatrix,
    status: IntakeStatus,
    missing: list[str],
    *,
    show_needs: bool,
) -> MemberIntakeOut:
    return MemberIntakeOut(
        user_id=row.user_id,
        display_name=row.display_name,
        role=row.role,
        is_builder=row.is_builder,
        status=status,
        missing=missing,
        answers=AnswersOut.of(row.intake, matrix, show_needs=show_needs),
    )


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(
        description=f"Up to {PROJECT_SUMMARY_MAX_LENGTH} characters (checked by the service, "
        "which answers `summary_too_long`). Empty removes the summary"
    )


class ProjectOut(BaseModel):
    team_id: uuid.UUID
    summary: str | None
    updated_at: datetime | None
    can_edit: bool = Field(description="You lead the team and the event hasn't started")

    @classmethod
    def of(cls, team_id: uuid.UUID, project: TeamProject | None, can_edit: bool) -> ProjectOut:
        return cls(
            team_id=team_id,
            summary=project.summary if project else None,
            updated_at=project.updated_at if project else None,
            can_edit=can_edit,
        )
