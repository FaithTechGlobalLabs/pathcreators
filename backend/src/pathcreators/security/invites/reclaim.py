"""The owner of an address takes back an account that an invite link set up for it.

An account set up from an invite link has a password chosen by whoever held the link:

* an **unlocked** link let them type any address: the address is only **vouched**
  (``email_vouched_via = invite``), never verified;
* a **locked** link named the address (``email_verified_via = invite``), but the link itself
  can be forwarded or stolen, so the organiser's word is not proof either.

Until someone proves the address by email, such an account is **invite-tainted**
(``invite_tainted``). The first proof by the email link or code (``reclaim_locked``, called by
the sign-in under the account row lock, after the identity is found) takes it back, before
the session starts:

* the password set through the invite link is deleted, and every invite link still open for
  the address (an earlier reset or setup link) is revoked;
* **every** session ends, every builder token is revoked, and every Creator sign-in it
  approved but hasn't collected is denied (``revoke_all_credentials``);
* the address becomes verified by email (``email_verified_via = email``);
* ``account.reclaimed_by_email_owner`` is written to the audit log.

The account keeps its roles (an event-manager link's role stays with the address's owner) and
what was done in it (team memberships, intake answers): they belong to the account, now the
owner's, who can leave a team they don't want. The web app tells them the password set
through the invite link was removed and how to get a new one.

An admin granting a role to an invite-tainted account would hand the role to whoever set its
password, so ``grant`` refuses unless the person signs in by email first, or the admin runs it
with ``--reclaim`` (``wipe_before_grant``: password, sessions, tokens and approvals gone, and
the address back to unproven). The same holds for an account whose password was last set with
an **event manager's reset link** (``manager_set_password``): the manager may have used the link
themselves, so the grant is refused unless the admin wipes first; a later password set any other
way (an admin's reset link) clears it. An email sign-in alone does not clear it (the password
the manager may know still works), so the wipe is the way.

The lock order (``pathcreators.security.revocation``) is the user row first, so a reclaim
never interleaves with a password sign-in, a reset, a Creator approval or a token collection.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.domain.users.identity import EMAIL_ISSUER
from pathcreators.domain.users.models import UserIdentity
from pathcreators.domain.users.service import VERIFIED_BY_EMAIL, VERIFIED_BY_INVITE
from pathcreators.security.device.models import RevokedReason
from pathcreators.security.invites.models import InviteLink
from pathcreators.security.passwords.models import UserPassword
from pathcreators.security.revocation import lock_user, revoke_all_credentials

log = structlog.get_logger(__name__)


def invite_tainted(identity: UserIdentity, has_password: bool) -> bool:
    """Not proven by email, and touched by an invite link (vouched, verified only by an
    organiser naming it, or given a password)."""
    if identity.email_verified and identity.email_verified_via == VERIFIED_BY_EMAIL:
        return False
    return bool(
        identity.email_vouched_via
        or has_password
        or identity.email_verified_via == VERIFIED_BY_INVITE
    )


async def manager_set_password(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """The account's current password was set with a reset link an event manager made
    (``UserPassword.source = manager_reset``, kept by a rehash), so whoever used that link may
    know it. A role given now could go to them: ``grant`` treats this like an invite-tainted
    account (refused unless wiped first). A new password set any other way (an admin's reset
    link) replaces the source."""
    found = await db.execute(
        select(UserPassword.user_id)
        .where(UserPassword.user_id == user_id, UserPassword.source == "manager_reset")
        .execution_options(populate_existing=True)
    )
    return found.first() is not None


async def _has_password(db: AsyncSession, user_id: uuid.UUID) -> bool:
    found = await db.execute(
        select(UserPassword.user_id)
        .where(UserPassword.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    return found.first() is not None


async def _wipe(
    db: AsyncSession, identity: UserIdentity, reason: RevokedReason, now: datetime
) -> dict[str, int | bool]:
    """Under the account lock: the password, every session, token and approval, and every
    invite link still open for the address (a reset or setup link issued earlier would let
    whoever holds it set a password again)."""
    user_id = identity.user_id
    links = (
        await db.execute(
            update(InviteLink)
            .where(
                func.lower(InviteLink.email) == identity.subject.lower(),
                InviteLink.used_at.is_(None),
                InviteLink.revoked_at.is_(None),
            )
            .values(revoked_at=now)
            .returning(InviteLink.id)
        )
    ).all()
    had_password = (
        await db.execute(
            delete(UserPassword)
            .where(UserPassword.user_id == user_id)
            .returning(UserPassword.user_id)
        )
    ).first() is not None
    revoked = await revoke_all_credentials(db, user_id, reason, now)
    return {
        "invite_login_removed": had_password,
        "sessions_ended": revoked.sessions,
        "builder_tokens_revoked": revoked.builder_tokens,
        "device_approvals_denied": revoked.device_approvals,
        "open_invite_links_revoked": len(links),
    }


async def reclaim_locked(
    db: AsyncSession, identity: UserIdentity, *, now: datetime | None = None
) -> bool:
    """The address of ``identity`` has just been proven by email; the caller holds the account
    row lock and read ``identity`` after taking it. Takes the account back if it is
    invite-tainted. True if it did. Does not commit."""
    user_id = identity.user_id
    if not invite_tainted(identity, await _has_password(db, user_id)):
        return False
    was = "vouched" if not identity.email_verified else "invite_verified"
    counts = await _wipe(db, identity, RevokedReason.ACCOUNT_RECLAIMED, now or datetime.now(UTC))
    identity.email_verified = True
    identity.email_verified_via = VERIFIED_BY_EMAIL
    await audit.record(
        db,
        actor=audit.Actor.user(user_id),
        action="account.reclaimed_by_email_owner",
        target_type="user",
        target_id=user_id,
        details={**counts, "was": was},
    )
    log.warning(
        "auth.account_reclaimed",
        user_id=str(user_id),
        was=was,
        sessions_ended=counts["sessions_ended"],
        builder_tokens_revoked=counts["builder_tokens_revoked"],
    )
    return True


async def _locked_identity(db: AsyncSession, email: str) -> UserIdentity | None:
    found = (
        await db.execute(
            select(UserIdentity).where(
                UserIdentity.issuer == EMAIL_ISSUER, UserIdentity.subject == email
            )
        )
    ).scalar_one_or_none()
    if found is None:
        return None
    await lock_user(db, found.user_id)
    return (
        await db.execute(
            select(UserIdentity)
            .where(UserIdentity.id == found.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def reclaim_for_email_owner(
    db: AsyncSession, email: str, *, now: datetime | None = None
) -> bool:
    """Lock the account of ``email`` (normalised) and reclaim it if it is invite-tainted. The
    sign-in itself uses ``reclaim_locked`` inside ``get_or_create_user``. Does not commit."""
    identity = await _locked_identity(db, email)
    return identity is not None and await reclaim_locked(db, identity, now=now)


class GrantTaint(StrEnum):
    """Why a role given now could go to someone else (``grant`` refuses unless wiped first)."""

    INVITE = "invite"
    """Set up through an invite link, and nobody has proved the address by email yet: an email
    sign-in fixes it (it reclaims the account)."""
    MANAGER_RESET = "manager_reset"
    """Its current password was set through an organiser's reset link: an email sign-in does
    NOT fix it (the address is already proven); only removing the password, or a new one the
    person sets another way, does."""


async def _grant_taint(db: AsyncSession, identity: UserIdentity) -> GrantTaint | None:
    if await manager_set_password(db, identity.user_id):
        return GrantTaint.MANAGER_RESET
    if invite_tainted(identity, await _has_password(db, identity.user_id)):
        return GrantTaint.INVITE
    return None


async def _grant_tainted(db: AsyncSession, identity: UserIdentity) -> bool:
    return await _grant_taint(db, identity) is not None


async def grant_taint(db: AsyncSession, email: str) -> GrantTaint | None:
    """For ``grant``: lock the account of ``email`` and say why a role given now could go to
    someone else, or None if it can't: invite-tainted, or its password last set through an
    organiser's reset link (``manager_set_password``). The refusal's words depend on it."""
    identity = await _locked_identity(db, email)
    return None if identity is None else await _grant_taint(db, identity)


async def account_is_invite_tainted(db: AsyncSession, email: str) -> bool:
    """``grant_taint`` as a yes or no."""
    return await grant_taint(db, email) is not None


async def wipe_before_grant(
    db: AsyncSession,
    email: str,
    *,
    now: datetime | None = None,
    by: uuid.UUID | None = None,
) -> bool:
    """``grant --reclaim`` (or an admin's "wipe and grant" on the People page, ``by`` them):
    before a role goes to an invite-tainted account, remove its password, end its sessions,
    tokens and Creator approvals, and make the address unproven again (only an email sign-in
    will open it). True if there was anything to wipe."""
    identity = await _locked_identity(db, email)
    if identity is None or not await _grant_tainted(db, identity):
        return False
    counts = await _wipe(db, identity, RevokedReason.ADMIN, now or datetime.now(UTC))
    identity.email_verified = False
    identity.email_verified_via = None
    identity.email_vouched_via = None
    await audit.record(
        db,
        actor=audit.Actor.user(by) if by else audit.Actor.system("admin-command"),
        action="account.wiped_before_grant",
        target_type="user",
        target_id=identity.user_id,
        details=counts,
    )
    return True
