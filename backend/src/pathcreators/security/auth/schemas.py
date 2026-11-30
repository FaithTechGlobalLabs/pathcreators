"""Request and response bodies for /api/auth."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from pathcreators.domain.users.models import DISPLAY_NAME_MAX_LENGTH, EMAIL_MAX_LENGTH


class EventRoleOut(BaseModel):
    event_id: uuid.UUID
    role: str


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    roles: list[str] = Field(description="Platform-wide roles, including implied ones")
    event_roles: list[EventRoleOut] = Field(
        description="Roles granted for single events (team roles come from the teams API)"
    )


class SessionOut(BaseModel):
    authenticated: bool
    user: UserOut | None
    csrf_token: str = Field(description="Send as X-CSRF-Token on POST/PUT/PATCH/DELETE")
    dev_login: bool = Field(description="The dev-only local login is available")


class SignedInOut(SessionOut):
    next: str | None = Field(description="Where the person was going before signing in")
    switched_from: str | None = Field(
        default=None,
        description="Name of a different account this browser was signed in to before",
    )
    password_removed: bool = Field(
        default=False,
        description="This sign-in proved the address and took back an account set up from an "
        "unlocked invite link: its password was removed and its other sessions ended",
    )


class LinkPreviewOut(BaseModel):
    email_hint: str = Field(description="Masked address the link signs in as, e.g. b***@x.org")


class StartIn(BaseModel):
    email: str = Field(max_length=EMAIL_MAX_LENGTH)
    next: str | None = Field(default=None, max_length=512)


class StartOut(BaseModel):
    status: Literal["check_email"] = "check_email"


class CodeIn(BaseModel):
    email: str = Field(max_length=EMAIL_MAX_LENGTH)
    code: str = Field(max_length=16)


class LinkIn(BaseModel):
    token: str = Field(min_length=16, max_length=128)


class ProfileIn(BaseModel):
    display_name: str = Field(max_length=DISPLAY_NAME_MAX_LENGTH * 2)


class DevLoginIn(BaseModel):
    email: str = Field(max_length=EMAIL_MAX_LENGTH)
