"""Set a password, and find what a password sign-in needs."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.users.identity import EMAIL_ISSUER
from pathcreators.domain.users.models import User, UserIdentity
from pathcreators.security.passwords.models import UserPassword


@dataclass(frozen=True)
class Credentials:
    user: User
    identity: UserIdentity
    password_hash: str | None


async def set_password_hash(
    db: AsyncSession, user_id: uuid.UUID, password_hash: str, *, now: datetime | None = None
) -> None:
    """Store (or replace) a user's password hash. Does not commit. The caller has checked
    the policy and hashed it (``hashing.hash_password``)."""
    changed = now or datetime.now(UTC)
    statement = insert(UserPassword).values(
        user_id=user_id, password_hash=password_hash, changed_at=changed
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[UserPassword.user_id],
            set_={"password_hash": statement.excluded.password_hash, "changed_at": changed},
        )
    )


async def credentials_for(db: AsyncSession, email: str) -> Credentials | None:
    """The account that signs in with ``email`` (already normalised), with its password hash
    (None if it never set one). None if there's no such account."""
    row = (
        await db.execute(
            select(User, UserIdentity, UserPassword.password_hash)
            .join(UserIdentity, UserIdentity.user_id == User.id)
            .outerjoin(UserPassword, UserPassword.user_id == User.id)
            .where(UserIdentity.issuer == EMAIL_ISSUER, UserIdentity.subject == email)
        )
    ).first()
    if row is None:
        return None
    user, identity, password_hash = row
    return Credentials(user, identity, password_hash)


async def has_password(db: AsyncSession, user_id: uuid.UUID) -> bool:
    return (
        await db.execute(select(UserPassword.user_id).where(UserPassword.user_id == user_id))
    ).first() is not None


async def lock_and_confirm(db: AsyncSession, user_id: uuid.UUID, checked_hash: str) -> bool:
    """Lock the account until the transaction ends and confirm the password checked a moment
    ago is still the one stored. False if a reclaim or a reset changed it meanwhile (the
    caller then refuses the sign-in)."""
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())
    current = (
        await db.execute(
            select(UserPassword.password_hash)
            .where(UserPassword.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return current == checked_hash
