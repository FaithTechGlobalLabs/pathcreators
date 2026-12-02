"""Request and response bodies for invite links and password sign-in."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from pathcreators.domain.users.models import DISPLAY_NAME_MAX_LENGTH, EMAIL_MAX_LENGTH
from pathcreators.security.invites.service import MAX_DAYS, MAX_LINKS_AT_ONCE, SETUP_DEFAULT_DAYS
from pathcreators.security.passwords.schemas import PASSWORD_FIELD_MAX


class InviteLinksCreateIn(BaseModel):
    role: str = Field(
        default="participant", max_length=32, description="participant or event-manager"
    )
    event_id: uuid.UUID | None = Field(
        default=None, description="Event the link is for; required for event managers"
    )
    email: str | None = Field(
        default=None, max_length=EMAIL_MAX_LENGTH, description="Lock the link to this address"
    )
    days: int = Field(default=SETUP_DEFAULT_DAYS, ge=1, le=MAX_DAYS)
    count: int = Field(default=1, ge=1, le=MAX_LINKS_AT_ONCE)


class PasswordResetLinkIn(BaseModel):
    email: str = Field(max_length=EMAIL_MAX_LENGTH)
    event_id: uuid.UUID | None = Field(
        default=None,
        description="Event managers: the event the person takes part in (required for them; "
        "admins leave it out)",
    )


class InviteLinkOut(BaseModel):
    id: uuid.UUID
    purpose: Literal["setup", "reset"]
    role: str | None
    role_label: str | None
    event_id: uuid.UUID | None
    event_name: str | None
    email: str | None = Field(description="The address the link is locked to, if any")
    created_by_name: str | None = Field(description="None when made with the admin command")
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    used_by_name: str | None
    revoked_at: datetime | None
    status: Literal["open", "used", "expired", "revoked"]


class MadeInviteLinkOut(InviteLinkOut):
    url: str = Field(description="Shown once: only a hash of the token is kept")


class MadeInviteLinksOut(BaseModel):
    links: list[MadeInviteLinkOut]


class InviteLinksOut(BaseModel):
    links: list[InviteLinkOut]
    can_make_manager_links: bool = Field(
        description="Admins may make event-manager and reset links; event managers only "
        "participant links for their events"
    )


class InviteLinkTokenIn(BaseModel):
    token: str = Field(min_length=16, max_length=128)


class InviteLinkPreviewOut(BaseModel):
    purpose: Literal["setup", "reset"]
    email: str | None = Field(description="The address the form is locked to, if any")
    role: str | None
    role_label: str | None
    event_name: str | None
    expires_at: datetime
    password_rules: str = Field(description="The password policy in plain words")
    password_min_length: int
    password_max_length: int


class InviteLinkAcceptIn(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    name: str | None = Field(default=None, max_length=DISPLAY_NAME_MAX_LENGTH * 2)
    email: str | None = Field(default=None, max_length=EMAIL_MAX_LENGTH)
    password: str = Field(max_length=PASSWORD_FIELD_MAX)
