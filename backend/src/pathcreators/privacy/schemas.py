"""Request and response bodies for ``/api/privacy``."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class BlockerOut(BaseModel):
    code: str = Field(examples=["leads_team"])
    message: str = Field(description="What to do first, in plain words")
    team_id: uuid.UUID | None = None


class DeletionCheckOut(BaseModel):
    can_delete: bool
    blockers: list[BlockerOut]


class DeletionIn(BaseModel):
    code: str = Field(
        max_length=20,
        description="The 6-digit code from the email `POST /api/privacy/me/deletion/code` sent",
    )


class CodeSentOut(BaseModel):
    status: str = Field(default="check_email", description="Always the same, sent or not")


class DeletedOut(BaseModel):
    deleted: bool = True
