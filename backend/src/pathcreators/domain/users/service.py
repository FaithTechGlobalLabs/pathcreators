"""Accounts and granted roles."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity, normalise_email
from pathcreators.domain.users.models import (
    DISPLAY_NAME_MAX_LENGTH,
    RoleGrant,
    User,
    UserIdentity,
)
from pathcreators.domain.users.roles import GRANTABLE_ROLES, PLATFORM_ONLY_ROLES, Role


class UserDisabledError(Exception):
    """The account exists but has been disabled."""


class RoleNotGrantableError(ValueError):
    """Only ``admin`` and ``event-manager`` are granted; team roles come from teams."""


@dataclass(frozen=True)
class Grant:
    role: Role
    event_id: uuid.UUID | None


def _now() -> datetime:
    return datetime.now(UTC)


def display_name_from_email(email: str) -> str:
    """A first guess at a name: ``maya.cohen+build@x`` becomes ``Maya Cohen``.

    The person can change it on their account page.
    """
    local = email.split("@", 1)[0].split("+", 1)[0]
    words = [w for w in re.split(r"[._\-]+", local) if w]
    name = " ".join(w[:1].upper() + w[1:] for w in words) or local or "PathCreators user"
    return name[:DISPLAY_NAME_MAX_LENGTH]


def clean_display_name(raw: str) -> str:
    """Collapse whitespace and drop control characters. Raises if nothing is left."""
    name = " ".join("".join(ch for ch in raw if ch.isprintable()).split())
    if not name:
        raise ValueError("Add a name")
    if len(name) > DISPLAY_NAME_MAX_LENGTH:
        raise ValueError(f"Use {DISPLAY_NAME_MAX_LENGTH} characters or fewer")
    return name


async def _identity(db: AsyncSession, issuer: str, subject: str) -> UserIdentity | None:
    result = await db.execute(
        select(UserIdentity).where(UserIdentity.issuer == issuer, UserIdentity.subject == subject)
    )
    return result.scalar_one_or_none()


async def _create(
    db: AsyncSession, identity: VerifiedIdentity, *, signed_in_at: datetime | None
) -> User:
    user = User(
        email=identity.email,
        display_name=display_name_from_email(identity.email),
        last_sign_in_at=signed_in_at,
    )
    db.add(user)
    await db.flush()
    db.add(
        UserIdentity(
            user_id=user.id,
            issuer=identity.issuer,
            subject=identity.subject,
            email=identity.email,
            email_verified=identity.email_verified,
            last_used_at=signed_in_at,
        )
    )
    await db.flush()
    return user


async def get_or_create_user(db: AsyncSession, identity: VerifiedIdentity) -> User:
    """The user behind ``identity``, created on first sign-in. Does not commit.

    Raises ``UserDisabledError`` for a disabled account. Safe against two first sign-ins racing:
    the loser re-reads the winner's row.
    """
    found = await _identity(db, identity.issuer, identity.subject)
    if found is None:
        try:
            async with db.begin_nested():
                return await _create(db, identity, signed_in_at=_now())
        except IntegrityError:
            found = await _identity(db, identity.issuer, identity.subject)
            if found is None:
                raise

    user = await db.get_one(User, found.user_id)
    if user.disabled_at is not None:
        raise UserDisabledError
    now = _now()
    found.last_used_at = now
    found.email = identity.email
    if identity.email_verified:
        found.email_verified = True
        user.email = identity.email
    user.last_sign_in_at = now
    return user


async def find_user_by_email(db: AsyncSession, email: str) -> User | None:
    """The user who signs in with this email address, if any."""
    found = await _identity(db, EMAIL_ISSUER, normalise_email(email))
    return None if found is None else await db.get(User, found.user_id)


async def ensure_user_for_email(db: AsyncSession, email: str) -> tuple[User, bool]:
    """Find the account for ``email`` or create it ahead of the first sign-in (for the
    admin bootstrap). The identity is marked unverified until the person signs in."""
    email = normalise_email(email)
    user = await find_user_by_email(db, email)
    if user is not None:
        return user, False
    identity = VerifiedIdentity(EMAIL_ISSUER, email, email, email_verified=False)
    return await _create(db, identity, signed_in_at=None), True


def _check_grantable(role: Role, event_id: uuid.UUID | None) -> None:
    if role not in GRANTABLE_ROLES:
        raise RoleNotGrantableError(
            f"{role.value} comes from team membership and cannot be granted directly"
        )
    if role in PLATFORM_ONLY_ROLES and event_id is not None:
        raise RoleNotGrantableError(
            f"{role.value} is platform-wide and cannot be limited to an event"
        )


async def grant_role(
    db: AsyncSession,
    user_id: uuid.UUID,
    role: Role,
    *,
    event_id: uuid.UUID | None = None,
    granted_by: uuid.UUID | None = None,
) -> bool:
    """Grant a role. Returns False if the user already had it. Does not commit.

    The grant is written to the audit log, by ``granted_by`` or, when that is None, by the
    system actor ``admin-command`` (the bootstrap command)."""
    _check_grantable(role, event_id)
    existing = await db.execute(
        select(RoleGrant.id).where(
            RoleGrant.user_id == user_id,
            RoleGrant.role == role.value,
            RoleGrant.event_id.is_(None) if event_id is None else RoleGrant.event_id == event_id,
        )
    )
    if existing.first() is not None:
        return False
    db.add(
        RoleGrant(
            user_id=user_id, role=role.value, event_id=event_id, granted_by_user_id=granted_by
        )
    )
    await db.flush()
    await _audit_grant(db, "role.granted", user_id, role, event_id, granted_by)
    return True


async def _audit_grant(
    db: AsyncSession,
    action: str,
    user_id: uuid.UUID,
    role: Role,
    event_id: uuid.UUID | None,
    by: uuid.UUID | None,
) -> None:
    await audit.record(
        db,
        actor=audit.Actor.user(by) if by else audit.Actor.system("admin-command"),
        action=action,
        target_type="user",
        target_id=user_id,
        event_id=event_id,
        details={"role": role.value, "scope": "event" if event_id else "every-event"},
    )


async def revoke_role(
    db: AsyncSession,
    user_id: uuid.UUID,
    role: Role,
    *,
    event_id: uuid.UUID | None = None,
    revoked_by: uuid.UUID | None = None,
) -> bool:
    """Remove a granted role. Returns False if the user did not have it. Does not commit.
    Audited like ``grant_role``."""
    result = await db.execute(
        delete(RoleGrant)
        .where(
            RoleGrant.user_id == user_id,
            RoleGrant.role == role.value,
            RoleGrant.event_id.is_(None) if event_id is None else RoleGrant.event_id == event_id,
        )
        .returning(RoleGrant.id)
    )
    if result.first() is None:
        return False
    await _audit_grant(db, "role.revoked", user_id, role, event_id, revoked_by)
    return True


async def grants_of(db: AsyncSession, user_id: uuid.UUID) -> list[Grant]:
    result = await db.execute(
        select(RoleGrant.role, RoleGrant.event_id)
        .where(RoleGrant.user_id == user_id)
        .order_by(RoleGrant.role, RoleGrant.event_id)
    )
    return [Grant(Role(role), event_id) for role, event_id in result.all()]


async def set_display_name(db: AsyncSession, user_id: uuid.UUID, raw: str) -> User:
    """Change a user's name (cleaned). Does not commit."""
    user = await db.get_one(User, user_id)
    user.display_name = clean_display_name(raw)
    return user
