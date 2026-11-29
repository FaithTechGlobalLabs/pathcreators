"""The answer of ``GET /api/creator/session`` (E06.S6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

WindowState = Literal["not_open", "open", "closed"]
DeployState = Literal["live", "deploying", "failed", "never_deployed"]


class SessionTeamOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str


class SessionEventOut(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str
    window_opens_at: datetime
    window_closes_at: datetime


class SessionWindowOut(BaseModel):
    state: WindowState
    seconds_left: int = Field(ge=0, description="Until the window closes (0 once it has)")
    opens_in_seconds: int = Field(ge=0, description="Until it opens (0 once it has)")


class SessionAIOut(BaseModel):
    status: Literal["ok", "near_limit", "reached", "not_set_up"]
    percent_used: int = Field(ge=0, le=100, description="Share of the closest limit used")
    budget_percent_used: int = Field(ge=0, le=100)
    message: str


class SessionRepositoryOut(BaseModel):
    name: str
    full_name: str | None
    url: str | None


class SessionDeployOut(BaseModel):
    state: DeployState
    app_url: str | None
    finished_at: datetime | None
    live_sha: str | None = Field(
        default=None,
        description="Short commit id the address serves (the latest deploy that succeeded); "
        "None when nothing has gone live yet, even if a deploy failed",
    )


class SessionPluginOut(BaseModel):
    version: str
    event_pinned: bool = Field(
        description="The event pins this version: Creator installs it even if it is older than "
        "the one it has (otherwise it never goes back to an older plugin)"
    )
    file: str
    sha256: str
    url: str
    checksums_url: str
    signature_url: str


class CreatorSessionOut(BaseModel):
    builder_name: str
    team: SessionTeamOut
    event: SessionEventOut
    window: SessionWindowOut
    ai_access: bool = Field(description="An approved team's builder: the gateways let them in")
    ai: SessionAIOut
    skill_level: str | None = Field(
        description="From the intake: never_built, some_experience, experienced"
    )
    project_summary: str | None
    repository: SessionRepositoryOut | None
    deploy: SessionDeployOut
    team_page_url: str
    plugin: SessionPluginOut | None = Field(description="The FaithTech plugin pinned for the event")
    server_time: datetime
    max_age_seconds: int
