"""The answer of ``GET /api/me/home`` (X-10)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from pathcreators.creator_session.schemas import DeployState, WindowState
from pathcreators.domain.events.schemas import EventCountsOut
from pathcreators.domain.events.service import EventStatus
from pathcreators.domain.teams.mine import EventPhase
from pathcreators.domain.teams.models import MemberRole, TeamStatus
from pathcreators.domain.teams.schemas import IntakeProgressOut, NextActionOut
from pathcreators.gateway.quota.views import Limiting, Status
from pathcreators.team_readiness.schemas import Environment

LIMIT_LABELS: dict[str, str] = {
    "budget": "your team's AI budget",
    "spend_cap": "the event's spend cap",
    "tokens": "your team's AI tokens",
    "requests": "your team's AI requests",
}


class HomeEventBriefOut(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str
    starts_at: datetime
    ends_at: datetime
    window_opens_at: datetime
    window_closes_at: datetime


class HomeDeployOut(BaseModel):
    state: DeployState
    app_url: str | None = Field(description="The team's web address, once it has one")
    finished_at: datetime | None = Field(description="When the latest deploy finished")


class HomeEnvironmentOut(BaseModel):
    state: Environment = Field(
        description="not_approved, waiting, setting_up, ready, problem, closed (as the team "
        "page's checklist says)"
    )
    ready: bool = Field(description="The hosting space and database are ready to use")


class HomeAIOut(BaseModel):
    status: Status = Field(description="ok, near_limit (80 % or more), reached, not_set_up")
    percent_used: int = Field(ge=0, le=100, description="Share of the binding limit used")
    limiting: Limiting | None = Field(
        description="The limit that binds: budget, spend_cap, tokens or requests"
    )
    limiting_label: str | None = Field(description="That limit in plain words")
    budget_percent_used: int = Field(ge=0, le=100, description="Share of the AI budget used")
    message: str = Field(description="One plain sentence, as on the team page")


class HomeWindowOut(BaseModel):
    """When AI access is open. The page counts down to ``closes_at`` itself, so this answer
    only changes when something real does (cache-friendly)."""

    state: WindowState
    opens_at: datetime
    closes_at: datetime = Field(description="The countdown's end")


class HomeStatusOut(BaseModel):
    deploy: HomeDeployOut
    environment: HomeEnvironmentOut
    ai: HomeAIOut
    window: HomeWindowOut


class HomeTeamOut(BaseModel):
    """Your current team: on a live event first, else the next upcoming, else the latest past."""

    id: uuid.UUID
    name: str
    status: TeamStatus
    my_role: MemberRole
    is_builder: bool
    event: HomeEventBriefOut
    event_phase: EventPhase
    my_intake: IntakeProgressOut
    next_action: NextActionOut
    status_strip: HomeStatusOut


class HomeManagedEventOut(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str
    starts_at: datetime
    ends_at: datetime
    window_closes_at: datetime
    phase: EventPhase
    status: EventStatus = Field(description="Where AI access is: upcoming, open, ended")
    counts: EventCountsOut
    href: str = Field(description="The event's page in the web app")


class HomeOut(BaseModel):
    role: Literal["admin", "manager", "leader", "builder", "participant", "newcomer"] = Field(
        description="What the page leads with: admin or manager (events), leader or builder or "
        "participant (the current team), newcomer (no team, nothing to manage)"
    )
    team: HomeTeamOut | None
    other_teams: int = Field(description="Teams you're on besides the current one")
    managed_events: list[HomeManagedEventOut] | None = Field(
        description="Events you manage, live first, then upcoming, then the latest past (at "
        "most 20); null unless you manage events or are an admin"
    )
