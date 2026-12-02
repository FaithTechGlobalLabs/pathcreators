"""Request and response bodies for /api/creator."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from pathcreators.security.device.service import BlockedReason


class DeviceCodeOut(BaseModel):
    """RFC 8628 §3.2 device authorization response."""

    device_code: str
    user_code: str = Field(description="Shown as XXXX-XXXX; the person types or checks it")
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    interval: int


class OAuthErrorOut(BaseModel):
    """RFC 6749 §5.2 error body (the device and token endpoints)."""

    error: str
    error_description: str | None = None


class BuilderOut(BaseModel):
    id: uuid.UUID
    display_name: str
    email: str


class TeamBriefOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str


class EventWindowOut(BaseModel):
    id: uuid.UUID
    name: str
    window_opens_at: datetime
    window_closes_at: datetime


class TokenOut(BaseModel):
    """RFC 6749 §5.1 access token response, plus who it is for (so Creator can say so)."""

    access_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105 - the RFC 6750 scheme
    expires_in: int = Field(description="Seconds until access ends, as the event stands now")
    expires_at: datetime = Field(description="Hard cap: the token never works after this")
    access_ends_at: datetime = Field(
        description="The event's current window close + grace (follows window changes)"
    )
    builder: BuilderOut
    team: TeamBriefOut
    event: EventWindowOut


class WhoAmIOut(BaseModel):
    builder: BuilderOut
    team: TeamBriefOut
    event: EventWindowOut
    token_id: uuid.UUID
    signed_in_at: datetime
    expires_at: datetime
    access_ends_at: datetime
    client_name: str
    device_name: str | None
    ai_access: bool = Field(
        description="Still a builder on an approved team (the event window is checked by the "
        "gateway on each request)"
    )


class UserCodeIn(BaseModel):
    user_code: str = Field(max_length=32)


class ApproveIn(UserCodeIn):
    team_id: uuid.UUID


class TeamChoiceOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    event_id: uuid.UUID
    event_name: str
    window_opens_at: datetime
    window_closes_at: datetime
    access_ends_at: datetime
    hard_expires_at: datetime


class BlockedOut(BaseModel):
    team_id: uuid.UUID
    team_name: str
    event_name: str
    reason: BlockedReason


class DeviceRequestOut(BaseModel):
    """What the approval page shows before the person decides."""

    user_code: str
    client_name: str
    device_name: str | None
    requested_at: datetime
    expires_at: datetime
    same_network: bool | None = Field(
        description="The browser is on the network `creator login` ran from (null: unknown)"
    )
    teams: list[TeamChoiceOut] = Field(description="Teams this person may approve it for")
    blocked: list[BlockedOut] = Field(description="Teams this person is on but can't use")


class DecisionOut(BaseModel):
    status: Literal["approved", "denied"]
    team_name: str | None = None
    event_name: str | None = None


class ReleaseBinaryOut(BaseModel):
    name: str
    os: str
    arch: str
    sha256: str
    url: str


class ReleaseOut(BaseModel):
    """What the team page needs to show the install commands."""

    available: bool
    version: str | None = None
    unix_command: str | None = Field(default=None, description="macOS and Linux one-liner")
    windows_command: str | None = Field(default=None, description="Windows PowerShell one-liner")
    checksums_url: str | None = None
    signature_url: str | None = None
    signing_key_url: str | None = None
    binaries: list[ReleaseBinaryOut] = Field(default_factory=list)


class SignInOut(BaseModel):
    """One of your Creator sign-ins (a computer with a builder token), for the account page."""

    id: uuid.UUID
    client_name: str = Field(description="What Creator said it was, e.g. Creator 0.3.0 on macOS")
    device_name: str | None = Field(
        description="The computer's name as Creator reported it (plain characters only)"
    )
    team: TeamBriefOut
    event_id: uuid.UUID
    event_name: str
    created_at: datetime = Field(description="When you signed in on that computer")
    last_used_at: datetime | None = Field(
        description="The latest AI or design request seen with it (null: none recorded)"
    )
    access_ends_at: datetime = Field(
        description="When it stops working as the event stands now (window close + grace)"
    )
    active: bool = Field(description="It works now (false once the event's access has ended)")


class SignInsOut(BaseModel):
    sign_ins: list[SignInOut] = Field(description="Newest first; revoked ones are not listed")
