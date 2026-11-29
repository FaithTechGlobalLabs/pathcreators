"""Request and response bodies of the credential admin API. No response carries a value."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from pathcreators.security.credentials.models import OrgCredential


class CredentialIn(BaseModel):
    """A new credential. ``value`` is write-only: it is sealed and never sent back."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    # Defaults on purpose: a missing field is reported by the service's own checks, so a 422
    # never echoes the request body (and with it the secret) back.
    name: str = Field(default="", description="Short id, e.g. anthropic-key-1")
    kind: str = Field(default="", description="What it is for, e.g. anthropic_api_key")
    description: str = Field(default="", description="One line for admins, never the secret")
    value: SecretStr = Field(default=SecretStr(""), description="The secret itself. Write-only.")


class CredentialRotateIn(BaseModel):
    """A replacement value for an existing credential. Write-only."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    value: SecretStr = Field(default=SecretStr(""), description="The new secret. Write-only.")


class CredentialOut(BaseModel):
    """What admins see about a credential: everything except the secret."""

    id: uuid.UUID
    name: str
    kind: str
    description: str
    version: int = Field(description="1 when created, +1 per rotation")
    encryption_key_id: str = Field(description="Which master key protects it (not secret)")
    created_at: datetime
    updated_at: datetime
    rotated_at: datetime | None
    retired_at: datetime | None = Field(description="Set while retired: never used")

    @classmethod
    def of(cls, credential: OrgCredential) -> CredentialOut:
        return cls(
            id=credential.id,
            name=credential.name,
            kind=credential.kind,
            description=credential.description,
            version=credential.version,
            encryption_key_id=credential.kek_id,
            created_at=credential.created_at,
            updated_at=credential.updated_at,
            rotated_at=credential.rotated_at,
            retired_at=credential.retired_at,
        )


class CredentialKindsOut(BaseModel):
    kinds: list[str]
