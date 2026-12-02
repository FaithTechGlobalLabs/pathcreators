"""What the help-request API takes and returns (E11.S2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from pathcreators.help.models import MESSAGE_MAX_LENGTH, NOTE_MAX_LENGTH

Status = Literal["open", "in_progress", "resolved"]
Source = Literal["web", "creator"]


class HelpRequestIn(BaseModel):
    """The team page's **Get help**: an optional message. The team context is added by the
    server."""

    model_config = ConfigDict(extra="forbid")

    message: str | None = Field(default=None, max_length=MESSAGE_MAX_LENGTH)


class CreatorHelpRequestIn(BaseModel):
    """``creator doctor --send``: the report from ``creator doctor --json`` and an optional
    message. The server checks the report's size and shape and removes anything that looks
    like a secret before keeping it."""

    model_config = ConfigDict(extra="forbid")

    message: str | None = Field(default=None, max_length=MESSAGE_MAX_LENGTH)
    doctor_report: dict[str, Any] | None = None


class PersonOut(BaseModel):
    user_id: uuid.UUID
    display_name: str


class DoctorSummaryOut(BaseModel):
    """The doctor report at a glance: its overall result and how many checks failed or
    warned."""

    overall: Literal["ok", "warn", "fail"]
    failed: int
    warnings: int
    creator_version: str


class MyHelpRequestOut(BaseModel):
    """A request as the member who sent it sees it on the team page."""

    id: uuid.UUID
    status: Status
    source: Source
    message: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    handled_by: PersonOut | None
    note: str | None
    has_doctor_report: bool
    redactions: int


class MyHelpRequestsOut(BaseModel):
    team_id: uuid.UUID
    requests: list[MyHelpRequestOut]
    can_ask: bool
    """False once you've sent as many as the rate limit allows for now."""
    retry_after_seconds: int | None


class TeamHelpRequestOut(BaseModel):
    """A request on the team's list, as a member of the team sees it (X-10). The member's
    message and the organiser's note stay with the person who asked: for anyone else's
    request they are null (``mine`` false), and the doctor report is never here."""

    id: uuid.UUID
    status: Status
    source: Source
    raised_by: PersonOut | None
    mine: bool = Field(description="You asked for this one")
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    handled_by: PersonOut | None = Field(description="The organiser on it, if anyone")
    message: str | None = Field(description="Your own words; null for someone else's request")
    note: str | None = Field(description="The organiser's note to you; null for someone else's")


class HelpCountsOut(BaseModel):
    """The team's help requests by status, for a badge."""

    open: int = Field(description="Nobody has picked these up yet")
    in_progress: int = Field(description="An organiser is on these")
    unresolved: int = Field(description="open + in_progress: the number on the badge")


class TeamHelpRequestsOut(BaseModel):
    team_id: uuid.UUID
    counts: HelpCountsOut
    requests: list[TeamHelpRequestOut] = Field(
        description="Not resolved yet (or every request with include_resolved), open first, "
        "newest first within a status"
    )


class TeamHelpCountOut(HelpCountsOut):
    team_id: uuid.UUID


class HelpRequestCreatedOut(MyHelpRequestOut):
    team_id: uuid.UUID
    team_page_url: str


class InboxItemOut(BaseModel):
    """A request in the managers' inbox."""

    id: uuid.UUID
    status: Status
    source: Source
    team_id: uuid.UUID
    team_name: str
    raised_by: PersonOut | None
    message: str | None
    created_at: datetime
    updated_at: datetime
    assigned_at: datetime | None
    resolved_at: datetime | None
    handled_by: PersonOut | None
    note: str | None
    doctor: DoctorSummaryOut | None
    redactions: int


class InboxOut(BaseModel):
    event_id: uuid.UUID
    counts: dict[str, int]
    """How many requests are in each status (the filter doesn't change these)."""
    requests: list[InboxItemOut]
    managers: list[PersonOut]
    """Who a request can be assigned to: the event's managers."""


class HelpRequestDetailOut(InboxItemOut):
    """One request with everything it carries: the team context and the doctor report."""

    team_context: dict[str, Any]
    doctor_report: dict[str, Any] | None


class HelpRequestUpdateIn(BaseModel):
    """What a manager changes. Fields left out stay as they are; ``handled_by_user_id: null``
    unassigns and ``note: ""`` clears the note."""

    model_config = ConfigDict(extra="forbid")

    handled_by_user_id: uuid.UUID | None = None
    status: Status | None = None
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)
