"""End everything that lets an account in, at once: sessions, Creator sign-ins it approved,
and builder tokens (X-8: an account reclaimed by its address's owner, a password reset).

``revoke_all_credentials`` is the one place this happens. Callers:

* ``security/invites/reclaim.py``: the owner of an address takes back an account someone set
  up for it from an unlocked invite link;
* ``security/invites/service.py``: a password reset link is used.

**Lock order, everywhere a credential is decided or revoked:** the existing ``users`` row
first, then ``invite_links``, then ``device_authorizations``, then ``builder_tokens``.

* a reclaim and ``grant --reclaim`` (``security/invites/reclaim.py``): user, then the open
  invite links for the address, then this module;
* a reset link (``security/invites/service.py`` ``accept_link``): the account it names, then
  the link (``use_link``), then this module;
* a setup link locks its invite link only: it makes a new account, there is no existing row;
  no path locks an invite link and then an existing user;
* Creator approve and deny (``security/device/router.py``) and the token endpoint's
  ``exchange`` (``security/device/service.py``): user, then the device authorization, then
  tokens.

So none of them can deadlock with another, and none can interleave with a reset:

* a session, an approval or a token made before the reset is ended by it;
* one attempted after it sees ``users.credentials_reset_at`` and refuses anything decided, or
  any session started, before then.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.users.models import User
from pathcreators.gateway.access import revocations
from pathcreators.security.auth.models import AuthSession
from pathcreators.security.device.models import (
    AuthorizationStatus,
    BuilderToken,
    DeviceAuthorization,
    RevokedReason,
)


@dataclass(frozen=True)
class Revoked:
    sessions: int
    device_approvals: int
    builder_tokens: int


async def lock_user(db: AsyncSession, user_id: uuid.UUID) -> datetime | None:
    """Lock the account row until the transaction ends (step one of the lock order) and return
    its ``credentials_reset_at`` as committed now."""
    row = (
        await db.execute(
            select(User.credentials_reset_at)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).first()
    return None if row is None else row[0]


def decided_before_reset(reset_at: datetime | None, session_created_at: datetime | None) -> bool:
    """An approval made from a session that started before the account's last credential
    reset (both times from the database's clock). A session the reset itself started has the
    same timestamp and is fine."""
    if reset_at is None:
        return False
    return session_created_at is None or session_created_at < reset_at


def session_predates_reset(reset_at: datetime | None, session_created_at: datetime) -> bool:
    return reset_at is not None and session_created_at < reset_at


async def revoke_all_credentials(
    db: AsyncSession, user_id: uuid.UUID, reason: RevokedReason, now: datetime
) -> Revoked:
    """Lock the account, end every session, deny every Creator sign-in it approved (or that
    is still pending on it), revoke every live builder token (and tell every gateway replica
    at once, ``revocations.note``), and stamp ``credentials_reset_at``. Does not commit."""
    await lock_user(db, user_id)
    sessions = (
        await db.execute(
            delete(AuthSession).where(AuthSession.user_id == user_id).returning(AuthSession.id)
        )
    ).all()
    approvals = (
        await db.execute(
            update(DeviceAuthorization)
            .where(
                DeviceAuthorization.decided_by_user_id == user_id,
                DeviceAuthorization.status.in_(
                    [AuthorizationStatus.PENDING.value, AuthorizationStatus.APPROVED.value]
                ),
            )
            .values(status=AuthorizationStatus.DENIED.value, decided_at=now)
            .returning(DeviceAuthorization.id)
        )
    ).all()
    tokens = (
        (
            await db.execute(
                update(BuilderToken)
                .where(BuilderToken.user_id == user_id, BuilderToken.revoked_at.is_(None))
                .values(revoked_at=now, revoked_reason=reason.value)
                .returning(BuilderToken.id)
            )
        )
        .scalars()
        .all()
    )
    revocations.note(db, tokens)
    # The database's clock (this transaction's start), the same clock that stamps a new
    # session's created_at: a session started in this same transaction (the reset's or
    # reclaim's own sign-in) is not "older" than the reset, and every earlier one is.
    await db.execute(update(User).where(User.id == user_id).values(credentials_reset_at=func.now()))
    return Revoked(len(sessions), len(approvals), len(tokens))
