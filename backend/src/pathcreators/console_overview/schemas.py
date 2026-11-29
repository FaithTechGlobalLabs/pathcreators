"""What the console overview API answers (E12.S1, OPS-01). Keys, not labels: the web app words
them.

Never in here: email addresses, GitHub usernames, support needs, help request messages or
error details beyond the plain-words ones the team-environments panel already shows managers.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from pathcreators.console_overview.attention import Attention
from pathcreators.gateway.quota.views import Limiting
from pathcreators.gateway.quota.views import Status as AIStatus
from pathcreators.orchestrator.state.machine import EnvState, PartState
from pathcreators.orchestrator.state.models import DatabaseSizeState


class OverviewStage(StrEnum):
    """Where a team is, in one word, for the status filter."""

    AWAITING_APPROVAL = "awaiting_approval"
    REJECTED = "rejected"
    SETTING_UP = "setting_up"
    """Approved; the hosting space and database are being made (or about to be)."""
    FAILED = "failed"
    AWAITING_REPO = "awaiting_repo"
    """Set up; waiting for the leader to create the repository (or it is being created)."""
    READY = "ready"
    ACTIVE = "active"
    CLOSED = "closed"
    REMOVING = "removing"


class OverviewMembersOut(BaseModel):
    total: int
    builders: int = Field(description="Members who build with Claude Code")
    participants: int = Field(description="Members on the web only")


class OverviewIntakeOut(BaseModel):
    complete: int
    total: int


class OverviewUsernamesOut(BaseModel):
    """Builders only: participants don't need a GitHub username."""

    verified: int = Field(description="Builders whose username GitHub confirmed")
    unverified: int = Field(description="Builders whose username GitHub hasn't confirmed")
    missing: int = Field(description="Builders with no GitHub username")


class OverviewPartOut(BaseModel):
    part: str
    state: PartState


class OverviewProvisioningOut(BaseModel):
    state: EnvState | None = Field(
        description="The environment's state; null while no environment exists yet"
    )
    parts: list[OverviewPartOut]
    last_error: str | None = Field(description="The latest failure, in plain words")


class OverviewRepoOut(BaseModel):
    created: bool = Field(description="GitHub created the repository")
    requested: bool = Field(description="The leader asked for it (it may still be in progress)")
    url: str | None
    problem: bool = Field(description="The last membership sync failed, or there's an orphan")


class OverviewInvitesOut(BaseModel):
    invited: int = Field(
        description="Current members' GitHub accounts invited to the repository, in any state"
    )
    accepted: int
    pending: int
    pending_over_24h: int
    failed: int = Field(description="Failed, expired, account gone or removal failed")


class OverviewOnboardingOut(BaseModel):
    onboarded: int = Field(description="Builders who have signed in with Creator")
    builders: int


class OverviewAIUsageOut(BaseModel):
    status: AIStatus
    percent_used: int = Field(ge=0, le=100, description="Share of the closest limit used")
    limiting: Limiting | None
    used_usd: float
    budget_usd: float = Field(description="The team's AI budget (the lower of its own and the cap)")
    spend_cap_usd: int


class OverviewDeployOut(BaseModel):
    status: str = Field(description="in_progress, succeeded or failed")
    started_at: datetime
    finished_at: datetime | None
    log_url: str


class OverviewHelpOut(BaseModel):
    open: int
    in_progress: int
    oldest_at: datetime | None = Field(description="When the oldest unresolved request came in")


class OverviewDatabaseOut(BaseModel):
    state: DatabaseSizeState
    bytes: int | None
    limit_mb: int


class TeamOverviewOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    team_status: str = Field(description="pending, approved or rejected")
    stage: OverviewStage
    needs_attention: bool
    attention: list[Attention] = Field(description="Why, most urgent first")
    members: OverviewMembersOut
    intake: OverviewIntakeOut
    usernames: OverviewUsernamesOut
    provisioning: OverviewProvisioningOut
    repo: OverviewRepoOut
    invites: OverviewInvitesOut
    onboarding: OverviewOnboardingOut
    ai: OverviewAIUsageOut
    design: OverviewAIUsageOut | None = Field(
        default=None,
        description="Design gateway usage; null until a design gateway registers a provider",
    )
    last_deploy: OverviewDeployOut | None
    deployed_ok: bool = Field(description="The app has deployed successfully at least once")
    help: OverviewHelpOut
    database: OverviewDatabaseOut | None


class OverviewCountsOut(BaseModel):
    teams: int
    needs_attention: int
    by_stage: dict[OverviewStage, int]


class EventOverviewOut(BaseModel):
    event_id: uuid.UUID
    event_name: str
    event_timezone: str
    window_opens_at: datetime
    window_closes_at: datetime
    window_open: bool = Field(description="The AI window is open now (opened, not yet closed)")
    generated_at: datetime
    counts: OverviewCountsOut
    teams: list[TeamOverviewOut] = Field(
        description="Most urgent first: by the most urgent reason (Attention order), then more "
        "reasons before fewer, then by name; teams on track last"
    )
