"""Accounts and granted roles."""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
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


VERIFIED_BY_EMAIL = "email"
"""``email_verified_via``: a sign-in link or code reached the address."""
VERIFIED_BY_INVITE = "invite"
"""``email_verified_via``: an organiser sent an invite link locked to the address."""
VOUCHED_BY_INVITE = "invite"
"""``email_vouched_via``: an organiser let the person in with an invite link that named no
address; the address they typed is unproven."""


async def _create(
    db: AsyncSession,
    identity: VerifiedIdentity,
    *,
    signed_in_at: datetime | None,
    display_name: str | None = None,
    verified_via: str | None = None,
    vouched_via: str | None = None,
) -> User:
    user = User(
        email=identity.email,
        display_name=display_name or display_name_from_email(identity.email),
        last_sign_in_at=signed_in_at,
    )
    db.add(user)
    await db.flush()
    if identity.email_verified and verified_via is None:
        verified_via = VERIFIED_BY_EMAIL
    db.add(
        UserIdentity(
            user_id=user.id,
            issuer=identity.issuer,
            subject=identity.subject,
            email=identity.email,
            email_verified=identity.email_verified,
            email_verified_via=verified_via if identity.email_verified else None,
            email_vouched_via=vouched_via,
            last_used_at=signed_in_at,
        )
    )
    await db.flush()
    return user


async def get_or_create_user(
    db: AsyncSession,
    identity: VerifiedIdentity,
    *,
    on_existing: Callable[[UserIdentity], Awaitable[object]] | None = None,
) -> User:
    """The user behind ``identity``, created on first sign-in. Does not commit.

    Raises ``UserDisabledError`` for a disabled account. Safe against two first sign-ins racing:
    the loser re-reads the winner's row.

    For an existing account the user row is locked (``FOR UPDATE``) and the identity read again
    after the lock; ``on_existing`` then sees it as committed, before this sign-in marks it
    verified. The email sign-in uses it to reclaim an account an invite link set up
    (``security/invites/reclaim.py``), with no gap a concurrent setup could slip into.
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

    await db.execute(select(User.id).where(User.id == found.user_id).with_for_update())
    found = (
        await db.execute(
            select(UserIdentity)
            .where(UserIdentity.id == found.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    if on_existing is not None:
        await on_existing(found)
    user = await db.get_one(User, found.user_id)
    if user.disabled_at is not None:
        raise UserDisabledError
    now = _now()
    found.last_used_at = now
    found.email = identity.email
    if identity.email_verified:
        found.email_verified = True
        found.email_verified_via = VERIFIED_BY_EMAIL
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


class AccountExistsError(Exception):
    """An account already signs in with this address."""


async def create_invited_user(
    db: AsyncSession, email: str, display_name: str, *, address_named_by_organiser: bool
) -> User:
    """A new account set up from an invite link. Does not commit.

    * The link named the address (``address_named_by_organiser``): the organiser vouched for
      that address, so it is verified (``email_verified_via = invite``).
    * The link named no address, so the person typed it: it is **not** verified, only vouched
      (``email_vouched_via = invite``). Enough to take part; the first person to prove the
      address by email reclaims the account (no pre-hijacking).

    Raises ``AccountExistsError`` if the address already has an account, including one made
    a moment ago by someone else (a setup link never takes over an existing account)."""
    email = normalise_email(email)
    if await _identity(db, EMAIL_ISSUER, email) is not None:
        raise AccountExistsError
    identity = VerifiedIdentity(
        EMAIL_ISSUER, email, email, email_verified=address_named_by_organiser
    )
    try:
        async with db.begin_nested():
            return await _create(
                db,
                identity,
                signed_in_at=_now(),
                display_name=clean_display_name(display_name),
                verified_via=VERIFIED_BY_INVITE if address_named_by_organiser else None,
                vouched_via=None if address_named_by_organiser else VOUCHED_BY_INVITE,
            )
    except IntegrityError:
        raise AccountExistsError from None


async def identity_for_email(db: AsyncSession, email: str) -> UserIdentity | None:
    """The email sign-in identity for this address, if any."""
    return await _identity(db, EMAIL_ISSUER, normalise_email(email))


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

    Every grant path comes here, so every grant first locks the account and revokes the
    password reset links still open for it: a reset link made before (an event manager's for a
    participant) must never set the password of someone who now holds a role.

    The grant is written to the audit log, by ``granted_by`` or, when that is None, by the
    system actor ``admin-command`` (the bootstrap command)."""
    _check_grantable(role, event_id)
    await _close_reset_links(db, user_id)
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


async def _close_reset_links(db: AsyncSession, user_id: uuid.UUID) -> int:
    """Lock the account (the lock order: user, then invite links), then revoke every open
    password reset link for its address. Returns how many."""
    from pathcreators.security.invites.models import InviteLink, InvitePurpose
    from pathcreators.security.revocation import lock_user

    await lock_user(db, user_id)
    user = await db.get(User, user_id)
    if user is None:
        return 0
    closed = (
        await db.execute(
            update(InviteLink)
            .where(
                InviteLink.purpose == InvitePurpose.RESET.value,
                func.lower(InviteLink.email) == user.email.lower(),
                InviteLink.used_at.is_(None),
                InviteLink.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
            .returning(InviteLink.id)
        )
    ).all()
    return len(closed)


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
