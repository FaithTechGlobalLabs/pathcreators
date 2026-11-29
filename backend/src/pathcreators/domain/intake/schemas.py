"""Request and response bodies for /api/intake."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.domain.intake.devices import DeviceFamily, DeviceMatrix, DeviceOption, Support
from pathcreators.domain.intake.github import (
    GitHubNotice,
    GitHubNoticeCode,
    GitHubState,
    github_state,
)
from pathcreators.domain.intake.models import (
    DEVICE_ID_MAX_LENGTH,
    NEEDS_MAX_LENGTH,
    PROJECT_SUMMARY_MAX_LENGTH,
    Intake,
    IntakeRole,
    SkillLevel,
    TeamProject,
)
from pathcreators.domain.intake.service import (
    IntakeStatus,
    MemberIntake,
    Viewer,
    needs_attention,
)
from pathcreators.domain.teams.models import MemberRole

GITHUB_INPUT_MAX_LENGTH = 200
"""Room for a pasted profile address; the username itself is at most 39 characters."""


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


class GitHubAccountOut(BaseModel):
    """The member's GitHub account (INT-02)."""

    username: str
    user_id: int | None = Field(
        description="GitHub's stable user id: the confirmed account when `verified`, a "
        "candidate waiting for the member's confirmation when `pending_confirmation`, null "
        "when unchecked"
    )
    avatar_url: str | None
    verified: bool = Field(
        description="The member saved it and GitHub confirmed the account then. Only "
        "verified accounts are ever invited to a team repository (E07.S2)"
    )
    state: GitHubState
    checked_at: datetime | None

    @classmethod
    def of(cls, intake: Intake) -> GitHubAccountOut | None:
        if intake.github_username is None:
            return None
        return cls(
            username=intake.github_username,
            user_id=intake.github_user_id,
            avatar_url=intake.github_avatar_url,
            verified=intake.github_verified,
            state=github_state(intake) or GitHubState.UNCHECKED,
            checked_at=intake.github_checked_at,
        )


class NoticeOut(BaseModel):
    """Something the member should know about what was just saved."""

    code: GitHubNoticeCode
    message: str

    @classmethod
    def of(cls, notice: GitHubNotice | None) -> NoticeOut | None:
        return None if notice is None else cls(code=notice.code, message=notice.message)


class AnswersOut(BaseModel):
    """A member's answers. ``needs`` is sensitive: only the member, the leader (while the team is
    open) and the event's managers ever receive it."""

    skill_level: SkillLevel | None
    roles: list[IntakeRole]
    device: DeviceOptionOut | None
    github: GitHubAccountOut | None = None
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
            return cls(
                skill_level=None, roles=[], device=None, github=None, needs=None, updated_at=None
            )
        return cls(
            skill_level=SkillLevel(intake.skill_level) if intake.skill_level else None,
            roles=[IntakeRole(r) for r in intake.roles],
            device=device_out(matrix, intake.device_os),
            github=GitHubAccountOut.of(intake),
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
    attention: list[str] = Field(
        description="Answers given but worth another look (not blocking), by field name: a "
        "GitHub username that isn't verified",
    )
    answers: AnswersOut
    github_notice: NoticeOut | None = Field(
        default=None,
        description="Only in the answer to a save: the GitHub username was saved but GitHub "
        "couldn't check it (busy or unreachable)",
    )


class IntakePatch(BaseModel):
    """Save-as-you-go: send only the answers you're changing. ``null`` clears one."""

    model_config = ConfigDict(extra="forbid")

    skill_level: SkillLevel | None = None
    roles: list[IntakeRole] | None = Field(default=None, max_length=len(IntakeRole))
    device_os: str | None = Field(default=None, max_length=DEVICE_ID_MAX_LENGTH)
    github_username: str | None = Field(
        default=None,
        max_length=GITHUB_INPUT_MAX_LENGTH,
        description="A GitHub username (``@name`` and a github.com profile address work too). "
        "Checked with GitHub before it is saved: `github_username_invalid` or "
        "`github_username_not_found` if it can't be. Empty or null removes it",
    )
    github_confirm_user_id: int | None = Field(
        default=None,
        description='With `github_username`: the account id the member just confirmed ("Is '
        'this you?"). Refused with `github_account_changed` if the name now belongs to '
        "another account",
    )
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
    attention: list[str]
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
        description="False for the leader once the team is no longer taking part (withdrawn): "
        "support needs are then for the event's managers only"
    )
    team_open: bool = Field(description="The team is taking part (pending, approved or rejected)")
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
        attention=needs_attention(row.intake),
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
