"""Create, rotate, list and (server-side only) open org credentials.

Write-only by design: ``create`` and ``rotate`` take a value; ``retire`` / ``restore`` take a
credential out of use and back (a retired one is never opened); nothing here returns one
except ``reveal``, which the gateways call in memory to authenticate upstream. No API route
calls ``reveal``. Every change is audited (``credential.created``, ``credential.rotated``,
``credential.rewrapped``) with names and versions only.

``create``/``rotate``/``rewrap_all`` add to the session's transaction and never commit: the
caller commits, so the audit entry and the change land together.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

import structlog
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.security.credentials.crypto import KeyRing
from pathcreators.security.credentials.models import (
    CREDENTIAL_KINDS,
    DESCRIPTION_MAX_LENGTH,
    OrgCredential,
)

log = structlog.get_logger(__name__)

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
VALUE_MIN_LENGTH = 8
VALUE_MAX_LENGTH = 8192
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class CredentialError(Exception):
    """A request the store refuses. ``code`` is stable; ``message`` is plain words and never
    contains the value."""

    code = "invalid_credential"

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class CredentialNameTakenError(CredentialError):
    code = "credential_name_taken"


class CredentialNotFoundError(CredentialError):
    code = "not_found"


class CredentialRetiredError(CredentialError):
    code = "credential_retired"


class CredentialInUseError(CredentialError):
    code = "credential_in_use"

    def __init__(self, message: str, *, upstreams: list[str]) -> None:
        super().__init__(message)
        self.upstreams = upstreams


def validate_name(name: str) -> str:
    name = name.strip()
    if not NAME_PATTERN.match(name):
        raise CredentialError(
            "Use 2 to 64 lower-case letters, digits, dashes or underscores, starting with a "
            "letter or digit (for example anthropic-key-1).",
            field="name",
        )
    return name


def validate_kind(kind: str) -> str:
    if kind not in CREDENTIAL_KINDS:
        raise CredentialError(
            f"Choose one of: {', '.join(CREDENTIAL_KINDS)}.",
            field="kind",
        )
    return kind


def validate_description(description: str) -> str:
    description = description.strip()
    if len(description) > DESCRIPTION_MAX_LENGTH or _CONTROL.search(description):
        raise CredentialError(
            f"Keep the description to one line of at most {DESCRIPTION_MAX_LENGTH} characters.",
            field="description",
        )
    return description


def validate_value(value: SecretStr) -> str:
    """The value, trimmed. Errors describe the problem, never the value."""
    plain = value.get_secret_value().strip()
    if len(plain) < VALUE_MIN_LENGTH:
        raise CredentialError(
            f"The secret looks too short: paste the whole key ({VALUE_MIN_LENGTH} characters "
            "or more).",
            field="value",
        )
    if len(plain) > VALUE_MAX_LENGTH:
        raise CredentialError(
            f"The secret is longer than {VALUE_MAX_LENGTH} characters. Paste only the key.",
            field="value",
        )
    if _CONTROL.search(plain):
        raise CredentialError(
            "The secret contains line breaks or other hidden characters. Paste it as one line.",
            field="value",
        )
    return plain


class CredentialStore:
    def __init__(self, keyring: KeyRing) -> None:
        self.keyring = keyring

    async def create(
        self,
        db: AsyncSession,
        *,
        name: str,
        kind: str,
        value: SecretStr,
        description: str = "",
        actor: audit.Actor,
    ) -> OrgCredential:
        name = validate_name(name)
        kind = validate_kind(kind)
        description = validate_description(description)
        plain = validate_value(value)
        if await self._by_name(db, name) is not None:
            raise CredentialNameTakenError(
                f"A credential named {name} already exists. Rotate it instead, or pick "
                "another name.",
                field="name",
            )
        credential = OrgCredential(
            id=uuid.uuid4(),
            name=name,
            kind=kind,
            description=description,
            version=1,
            created_by_user_id=actor.user_id,
        )
        credential.store(self.keyring.seal(plain, credential_id=credential.id, version=1))
        try:
            async with db.begin_nested():  # a savepoint: the caller's transaction survives
                db.add(credential)
                await db.flush()
        except IntegrityError:  # a concurrent create with the same name
            raise CredentialNameTakenError(
                f"A credential named {name} already exists.", field="name"
            ) from None
        await audit.record(
            db,
            actor=actor,
            action="credential.created",
            target_type="credential",
            target_id=credential.id,
            details={"name": name, "kind": kind, "version": 1, "key_id": credential.kek_id},
        )
        log.info("credential.created", name=name, kind=kind, version=1)
        return credential

    async def rotate(
        self,
        db: AsyncSession,
        credential_id: uuid.UUID,
        *,
        value: SecretStr,
        actor: audit.Actor,
    ) -> OrgCredential:
        plain = validate_value(value)
        credential = await self._get(db, credential_id, for_update=True)
        if credential.retired_at is not None:
            raise CredentialRetiredError(
                f"{credential.name} is retired. Restore it first if you want to use it again."
            )
        version = credential.version + 1
        credential.store(self.keyring.seal(plain, credential_id=credential.id, version=version))
        credential.version = version
        credential.rotated_at = datetime.now(UTC)
        credential.rotated_by_user_id = actor.user_id
        await db.flush()
        await db.refresh(credential)  # updated_at is set by the database
        await audit.record(
            db,
            actor=actor,
            action="credential.rotated",
            target_type="credential",
            target_id=credential.id,
            details={"name": credential.name, "version": version, "key_id": credential.kek_id},
        )
        log.info("credential.rotated", name=credential.name, version=version)
        return credential

    async def list(self, db: AsyncSession) -> list[OrgCredential]:
        result = await db.execute(select(OrgCredential).order_by(OrgCredential.name))
        return list(result.scalars().all())

    async def reveal(self, db: AsyncSession, credential_id: uuid.UUID) -> SecretStr:
        """The plaintext, for server-side use only (calling an upstream). Never return it
        from an API, never log it."""
        credential = await self._get(db, credential_id)
        if credential.retired_at is not None:
            raise CredentialRetiredError(f"{credential.name} is retired")
        return SecretStr(
            self.keyring.open(
                credential.sealed(), credential_id=credential.id, version=credential.version
            )
        )

    async def retire(
        self, db: AsyncSession, credential_id: uuid.UUID, *, actor: audit.Actor
    ) -> OrgCredential:
        """Stop a credential from ever being opened (until ``restore``). Refused while an
        enabled upstream uses it: disable or re-key that upstream first."""
        credential = await self._get(db, credential_id, for_update=True)
        if credential.retired_at is not None:
            return credential
        users = list(
            (
                await db.execute(
                    text(
                        "SELECT name FROM upstreams WHERE credential_id = :id AND enabled"
                        " ORDER BY name"
                    ),
                    {"id": credential.id},
                )
            ).scalars()
        )
        if users:
            raise CredentialInUseError(
                f"{credential.name} is used by {', '.join(users)}. Disable those upstreams or "
                "give them another key first.",
                upstreams=users,
            )
        credential.retired_at = datetime.now(UTC)
        await db.flush()
        await db.refresh(credential)
        await audit.record(
            db,
            actor=actor,
            action="credential.retired",
            target_type="credential",
            target_id=credential.id,
            details={"name": credential.name, "version": credential.version},
        )
        log.info("credential.retired", name=credential.name)
        return credential

    async def restore(
        self, db: AsyncSession, credential_id: uuid.UUID, *, actor: audit.Actor
    ) -> OrgCredential:
        credential = await self._get(db, credential_id, for_update=True)
        if credential.retired_at is None:
            return credential
        credential.retired_at = None
        await db.flush()
        await db.refresh(credential)
        await audit.record(
            db,
            actor=actor,
            action="credential.restored",
            target_type="credential",
            target_id=credential.id,
            details={"name": credential.name, "version": credential.version},
        )
        return credential

    async def rewrap_all(self, db: AsyncSession, *, actor: audit.Actor) -> int:
        """Re-seal every data key under the active master key (after a master-key rotation).
        Returns how many rows changed."""
        result = await db.execute(select(OrgCredential).with_for_update())
        changed = 0
        for credential in result.scalars().all():
            if credential.kek_id == self.keyring.active.kid:
                continue
            previous = credential.kek_id
            credential.store(
                self.keyring.rewrap(
                    credential.sealed(), credential_id=credential.id, version=credential.version
                )
            )
            await audit.record(
                db,
                actor=actor,
                action="credential.rewrapped",
                target_type="credential",
                target_id=credential.id,
                details={
                    "name": credential.name,
                    "from_key_id": previous,
                    "to_key_id": credential.kek_id,
                },
            )
            changed += 1
        await db.flush()
        log.info("credential.rewrapped", count=changed, key_id=self.keyring.active.kid)
        return changed

    async def _by_name(self, db: AsyncSession, name: str) -> OrgCredential | None:
        result = await db.execute(select(OrgCredential).where(OrgCredential.name == name))
        return result.scalar_one_or_none()

    async def _get(
        self, db: AsyncSession, credential_id: uuid.UUID, *, for_update: bool = False
    ) -> OrgCredential:
        query = select(OrgCredential).where(OrgCredential.id == credential_id)
        if for_update:
            query = query.with_for_update()
        credential = (await db.execute(query)).scalar_one_or_none()
        if credential is None:
            raise CredentialNotFoundError("We can't find that credential.")
        return credential
