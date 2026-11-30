"""Request bodies for password sign-in."""

from __future__ import annotations

from pydantic import BaseModel, Field

from pathcreators.domain.users.models import EMAIL_MAX_LENGTH

PASSWORD_FIELD_MAX = 1024
"""The body limit. The policy (128 characters) answers with a plain message below that."""


class PasswordSignInIn(BaseModel):
    email: str = Field(max_length=EMAIL_MAX_LENGTH)
    password: str = Field(max_length=PASSWORD_FIELD_MAX)
    next: str | None = Field(default=None, max_length=512)
