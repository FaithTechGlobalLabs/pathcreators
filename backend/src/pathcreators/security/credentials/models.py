"""Org credentials: upstream API keys and other organisation secrets, sealed (NFR-01).

One row per credential. Rotating replaces the sealed value and bumps ``version``; the
previous value is not kept. The plaintext never touches the database, the API or the logs:
only the gateway (and the design gateway) open a value, in memory, to call an upstream.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from pathcreators.db.base import Base, Timestamps, UUIDPrimaryKey
from pathcreators.security.credentials.crypto import SealedValue

NAME_MAX_LENGTH = 64
KIND_MAX_LENGTH = 32
DESCRIPTION_MAX_LENGTH = 200
KEK_ID_MAX_LENGTH = 32

CREDENTIAL_KINDS = (
    "anthropic_api_key",
    "cloud_credential",
    "provider_api_key",
    "mobbin_api_key",
    "other",
)
"""What a credential is for. ``anthropic_api_key``: a key of the Anthropic API key pool
(tier 1, ADR-001); ``cloud_credential``: cloud-provider Claude (Bedrock / Vertex);
``provider_api_key``: another LLM provider (GW-15); ``mobbin_api_key``: the design gateway."""

_KINDS_SQL = ", ".join(f"'{k}'" for k in CREDENTIAL_KINDS)


class OrgCredential(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "org_credentials"
    __table_args__ = (
        CheckConstraint("name ~ '^[a-z0-9][a-z0-9_-]{1,63}$'", name="name_format"),
        CheckConstraint(f"kind IN ({_KINDS_SQL})", name="kind"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "octet_length(nonce) = 12 AND octet_length(dek_nonce) = 12", name="nonce_length"
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), unique=True)
    """Short id people and upstream records use, e.g. ``anthropic-key-1``. Not secret."""
    kind: Mapped[str] = mapped_column(String(KIND_MAX_LENGTH))
    description: Mapped[str] = mapped_column(String(DESCRIPTION_MAX_LENGTH), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    """1 when created, +1 on every rotation. Part of the encryption's associated data."""

    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    dek_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    kek_id: Mapped[str] = mapped_column(String(KEK_ID_MAX_LENGTH))
    """Which master key wrapped the data key (see ``crypto.py``)."""

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column()
    """Who added it. No foreign key, like the audit log: the record outlives the account."""
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rotated_by_user_id: Mapped[uuid.UUID | None] = mapped_column()
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """Set when an admin retired it (E12.S4): it is never opened again until restored, and no
    enabled upstream may use it."""

    def sealed(self) -> SealedValue:
        return SealedValue(
            ciphertext=self.ciphertext,
            nonce=self.nonce,
            wrapped_dek=self.wrapped_dek,
            dek_nonce=self.dek_nonce,
            kek_id=self.kek_id,
        )

    def store(self, sealed: SealedValue) -> None:
        self.ciphertext = sealed.ciphertext
        self.nonce = sealed.nonce
        self.wrapped_dek = sealed.wrapped_dek
        self.dek_nonce = sealed.dek_nonce
        self.kek_id = sealed.kek_id

    def __repr__(self) -> str:  # never the sealed bytes
        return f"OrgCredential(name={self.name!r}, kind={self.kind!r}, version={self.version})"
