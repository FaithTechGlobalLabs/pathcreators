"""What the intake summary API answers (INT-04). Keys, not labels: the web app words them.

Never in here: support needs (sensitive, see ``domain/intake``), email addresses or GitHub
usernames. A flagged member is named by display name so the organiser knows whom to chase.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from pathcreators.domain.intake.devices import Support
from pathcreators.domain.intake.service import IntakeStatus


class IntakeFlag(StrEnum):
    """Why a member needs the organiser's attention."""

    GITHUB_MISSING = "github_missing"
    """A builder with no GitHub username: they can't be invited to the team repo."""
    GITHUB_UNVERIFIED = "github_unverified"
    """A username GitHub hasn't confirmed (unchecked, or waiting for the member to confirm)."""
    DEVICE_UNSUPPORTED = "device_unsupported"
    """A device Creator doesn't support (D-12)."""
    DEVICE_UNKNOWN = "device_unknown"
    """A device we can't promise works, or "I'm not sure"."""
    INTAKE_INCOMPLETE = "intake_incomplete"
    """Required answers are still missing (``missing``)."""


class IntakeCount(BaseModel):
    key: str
    count: int


class GitHubUsernameCounts(BaseModel):
    verified: int
    unverified: int
    missing: int = Field(description="Builders with no username (participants don't need one)")


class IntakeStatusCounts(BaseModel):
    complete: int
    in_progress: int
    not_started: int


class IntakeMix(BaseModel):
    """Counts over a set of people (a team, or the whole event)."""

    members: int
    builders: int
    participants: int
    status: IntakeStatusCounts
    skill: list[IntakeCount] = Field(
        description="Per skill level (never_built, some_experience, experienced), then "
        "not_answered",
    )
    roles: list[IntakeCount] = Field(description="Per role; a person can pick several")
    device_family: list[IntakeCount] = Field(
        description="Per device family (macos, windows, linux, chromeos, tablet, none, unknown), "
        "then not_answered",
    )
    device_support: list[IntakeCount] = Field(
        description="supported, unsupported, unknown, not_answered"
    )
    github: GitHubUsernameCounts
    flagged_members: int


class FlaggedMember(BaseModel):
    user_id: uuid.UUID
    display_name: str
    is_builder: bool
    is_leader: bool
    status: IntakeStatus
    missing: list[str] = Field(description="Required answers still missing, by field name")
    flags: list[IntakeFlag]
    device_support: Support | None


class TeamIntakeSummaryOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    team_status: str
    mix: IntakeMix
    flagged: list[FlaggedMember]


class ReminderPlanOut(BaseModel):
    days_before: list[int] = Field(description="When reminders go out, in days before the start")
    enabled: bool
    next_at: datetime | None = Field(description="When the next reminder is due (UTC)")


class EventIntakeSummaryOut(BaseModel):
    event_id: uuid.UUID
    event_name: str
    event_starts_at: datetime
    event_timezone: str
    generated_at: datetime
    totals: IntakeMix
    teams: list[TeamIntakeSummaryOut] = Field(description="Teams taking part, by name")
    reminders: ReminderPlanOut
