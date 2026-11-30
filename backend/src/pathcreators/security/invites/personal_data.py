"""Invite links and passwords as personal data (NFR-11, the privacy extension point).

* ``invite_links``: a link locked to an address holds that address. Shown in the person's
  export (made, used, expiry; never a token, only a hash is kept). Account deletion deletes
  the links locked to their addresses; the maker and user references are cleared by the
  ``users`` foreign keys (``SET NULL``). Links go 30 days after they were used, revoked or
  expired (the audit log keeps who made and used each one).
* ``user_passwords``: the export says whether a password is set and when it last changed,
  never the hash. It goes with the account (``CASCADE``).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.users.models import User, UserIdentity
from pathcreators.privacy import personal_data_source, retention_policy
from pathcreators.security.invites.models import InviteLink
from pathcreators.security.passwords.models import UserPassword

POLICY = "auth.invite_links"
KEEP_FOR = timedelta(days=30)


@retention_policy(
    POLICY, description="Invite links, 30 days after they were used, revoked or expired."
)
async def delete_old_links(db: AsyncSession, now: datetime) -> int:
    cutoff = now - KEEP_FOR
    result = await db.execute(
        delete(InviteLink)
        .where(
            or_(
                InviteLink.expires_at < cutoff,
                InviteLink.used_at < cutoff,
                InviteLink.revoked_at < cutoff,
            )
        )
        .returning(InviteLink.id)
    )
    return len(result.all())


async def _addresses(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    user = await db.get(User, user_id)
    rows = await db.scalars(select(UserIdentity.email).where(UserIdentity.user_id == user_id))
    found = {e.lower() for e in rows.all()}
    if user is not None:
        found.add(user.email.lower())
    return sorted(found)


async def export_invites(db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    addresses = await _addresses(db, user_id)
    links = await db.scalars(
        select(InviteLink)
        .where(
            or_(
                InviteLink.used_by_user_id == user_id,
                func.lower(InviteLink.email).in_(addresses),
            )
        )
        .order_by(InviteLink.created_at)
    )
    password = await db.get(UserPassword, user_id)
    return {
        "password": {
            "set": password is not None,
            "changed_at": password.changed_at.isoformat() if password else None,
        },
        "invite_links": [
            {
                "purpose": link.purpose,
                "role": link.role,
                "created_at": link.created_at.isoformat(),
                "expires_at": link.expires_at.isoformat(),
                "used_at": link.used_at.isoformat() if link.used_at else None,
                "revoked_at": link.revoked_at.isoformat() if link.revoked_at else None,
                "locked_to_your_address": link.email is not None,
            }
            for link in links.all()
        ],
    }


async def erase_invites(db: AsyncSession, user_id: uuid.UUID) -> int:
    addresses = await _addresses(db, user_id)
    result = await db.execute(
        delete(InviteLink)
        .where(func.lower(InviteLink.email).in_(addresses))
        .returning(InviteLink.id)
    )
    return len(result.all())


personal_data_source("invites", export=export_invites, erase=erase_invites)
