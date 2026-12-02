"""People and roles (#48): what the admin page shows and changes.

The web version of the role commands in ``pathcreators.domain.users.cli`` (``list``, ``grant``,
``revoke``), with the same rules:

* ``grant`` takes an email address and creates the account if the person has never signed
  in (it becomes theirs at their first sign-in);
* it refuses an **invite-tainted** account (set up through an invite link, the address never
  proven by email), because the role could go to whoever set its password, unless the admin
  asks to wipe it first (``reclaim``, the CLI's ``--reclaim``: ``wipe_before_grant``);
* every grant, revoke and wipe is audited, by the admin who made it.

One more rule the CLI doesn't need: an admin can't remove their own admin role here, so
nobody locks the last admin out by a slip of the mouse.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.users.identity import EMAIL_ISSUER, InvalidEmailError, normalise_email
from pathcreators.domain.users.models import RoleGrant, User, UserIdentity
from pathcreators.domain.users.roles import GRANTABLE_ROLES, Role
from pathcreators.domain.users.service import (
    RoleNotGrantableError,
    ensure_user_for_email,
    grant_role,
    revoke_role,
)

LIST_LIMIT = 200


class PeopleError(Exception):
    """A refusal, with a code for the web app and a message written for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# The admin's way through, on the People page, whatever the reason.
REMOVE_AND_GIVE = (
    'Or choose "Remove password and give role": it removes the password and signs the account '
    "out everywhere, so only someone who can read the email can open it."
)

UNPROVEN = {
    # An email sign-in proves the address and reclaims the account, so asking them works.
    "invite": (
        "{email} has a password someone else may know: it was set through an invite link, and "
        "nobody has proved the address by email yet. A role given now could go to whoever set "
        "it. Ask them to sign in with an email link or code first, then try again. "
        + REMOVE_AND_GIVE
    ),
    # The address is already proven: signing in by email changes nothing here.
    "manager_reset": (
        "{email}'s password was set through an organiser's reset link, so whoever used that "
        "link may know it, and a role given now could go to them. Signing in by email won't "
        'change that. Choose "Remove password and give role": it removes the password and '
        "signs the account out everywhere, so only someone who can read the email can open it. "
        "Or make them a reset link yourself and try again once they've set a new password."
    ),
}

LAST_ADMIN = (
    "That would leave PathCreators with no FaithTech admin. Make someone else an admin first."
)


@dataclass
class PersonGrant:
    role: str
    event_id: uuid.UUID | None
    event_name: str | None


@dataclass
class Person:
    user_id: uuid.UUID
    email: str
    display_name: str
    last_sign_in_at: datetime | None
    disabled: bool
    invite_unproven: bool
    grants: list[PersonGrant] = field(default_factory=list)


@dataclass
class GrantResult:
    person: Person
    granted: bool
    created: bool
    wiped: bool


def _unproven(identity: UserIdentity | None, has_password: bool) -> bool:
    from pathcreators.security.invites.reclaim import invite_tainted

    return identity is not None and invite_tainted(identity, has_password)


async def _people(db: AsyncSession, query: Select[User]) -> list[Person]:
    from pathcreators.security.passwords.models import UserPassword

    users = list((await db.execute(query)).scalars())
    if not users:
        return []
    ids = [u.id for u in users]
    identities = {
        i.user_id: i
        for i in (
            await db.execute(
                select(UserIdentity).where(
                    UserIdentity.user_id.in_(ids), UserIdentity.issuer == EMAIL_ISSUER
                )
            )
        ).scalars()
    }
    with_password = set(
        (
            await db.execute(select(UserPassword.user_id).where(UserPassword.user_id.in_(ids)))
        ).scalars()
    )
    # One query for the whole page: whose current password a manager's reset link set.
    manager_set = set(
        (
            await db.execute(
                select(UserPassword.user_id).where(
                    UserPassword.user_id.in_(ids), UserPassword.source == "manager_reset"
                )
            )
        ).scalars()
    )
    grants: dict[uuid.UUID, list[PersonGrant]] = {}
    rows = await db.execute(
        select(RoleGrant.user_id, RoleGrant.role, RoleGrant.event_id, Event.name)
        .outerjoin(Event, Event.id == RoleGrant.event_id)
        .where(RoleGrant.user_id.in_(ids))
        .order_by(RoleGrant.role, Event.name.nulls_first())
    )
    for user_id, role, event_id, event_name in rows.all():
        grants.setdefault(user_id, []).append(PersonGrant(role, event_id, event_name))
    return [
        Person(
            user_id=u.id,
            email=u.email,
            display_name=u.display_name,
            last_sign_in_at=u.last_sign_in_at,
            disabled=u.disabled_at is not None,
            invite_unproven=u.id in manager_set
            or _unproven(identities.get(u.id), u.id in with_password),
            grants=grants.get(u.id, []),
        )
        for u in users
    ]


async def list_people(
    db: AsyncSession, *, search: str | None = None, limit: int = LIST_LIMIT
) -> tuple[list[Person], bool]:
    """People with a granted role first, then everyone else, by email; ``search`` matches the
    email or the name. Returns at most ``limit`` and whether there were more."""
    has_role = select(RoleGrant.id).where(RoleGrant.user_id == User.id).exists()
    query = select(User).order_by(has_role.desc(), User.email).limit(limit + 1)
    text = (search or "").strip()
    if text:
        # The person's text is matched literally: % and _ are not wildcards here.
        escaped = text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        query = query.where(
            or_(
                func.lower(User.email).like(like, escape="\\"),
                func.lower(User.display_name).like(like, escape="\\"),
            )
        )
    people = await _people(db, query)
    return people[:limit], len(people) > limit


async def person(db: AsyncSession, user_id: uuid.UUID) -> Person | None:
    found = await _people(db, select(User).where(User.id == user_id))
    return found[0] if found else None


async def _found(db: AsyncSession, user_id: uuid.UUID) -> Person:
    found = await person(db, user_id)
    if found is None:  # pragma: no cover - the row was written in this transaction
        raise PeopleError("not_found", "We can't find that person.")
    return found


def _role(raw: str) -> Role:
    if raw not in {r.value for r in GRANTABLE_ROLES}:
        raise PeopleError("role_not_grantable", "Choose organiser or FaithTech admin.")
    return Role(raw)


async def _check_event(db: AsyncSession, event_id: uuid.UUID | None) -> None:
    if event_id is not None and await db.get(Event, event_id) is None:
        raise PeopleError("event_not_found", "We can't find that event. It may have been deleted.")


async def grant(
    db: AsyncSession,
    *,
    email: str,
    role: str,
    event_id: uuid.UUID | None,
    reclaim: bool,
    by: uuid.UUID,
) -> GrantResult:
    """Grant ``role`` to the account of ``email`` (created if need be), as admin ``by``.
    Refuses an invite-tainted account unless ``reclaim``. Does not commit; on a refusal the
    caller rolls back (the check holds the account lock)."""
    from pathcreators.security.invites.reclaim import grant_taint, wipe_before_grant

    try:
        address = normalise_email(email)
    except InvalidEmailError:
        raise PeopleError(
            "invalid_email", "That doesn't look like an email address. Check it and try again."
        ) from None
    wanted = _role(role)
    await _check_event(db, event_id)
    wiped = False
    # The account first (made if need be), then the check under its lock, held until the
    # commit: an account an invite link sets up a moment before can't slip between the check
    # and the grant, and nobody signs in with a tainted password in between.
    user, created = await ensure_user_for_email(db, address)
    taint = await grant_taint(db, address)
    if taint is not None:
        if not reclaim:
            raise PeopleError("account_unproven", UNPROVEN[taint.value].format(email=address))
        wiped = await wipe_before_grant(db, address, by=by)
    try:
        granted = await grant_role(db, user.id, wanted, event_id=event_id, granted_by=by)
    except RoleNotGrantableError:
        raise PeopleError(
            "role_not_grantable",
            "FaithTech admin is for every event: it can't be limited to one.",
        ) from None
    await db.flush()
    found = await _found(db, user.id)
    return GrantResult(person=found, granted=granted, created=created, wiped=wiped)


async def refuse_last_admin(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Before taking the admin role from ``user_id`` (the People page and the CLI): lock every
    admin grant until the commit, so two revokes at once are decided one after the other, and
    refuse one that would leave no admin."""
    admins = set(
        (
            await db.execute(
                select(RoleGrant.user_id)
                .where(RoleGrant.role == Role.ADMIN.value)
                .with_for_update()
            )
        ).scalars()
    )
    if user_id in admins and not admins - {user_id}:
        raise PeopleError("last_admin", LAST_ADMIN)


async def revoke(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    role: str,
    event_id: uuid.UUID | None,
    by: uuid.UUID,
) -> Person:
    """Take ``role`` (for ``event_id``, or every event) away from ``user_id``. Does not commit."""
    wanted = _role(role)
    if wanted is Role.ADMIN and user_id == by:
        raise PeopleError(
            "own_admin",
            "You can't remove your own admin role. Ask another FaithTech admin to do it.",
        )
    if await db.get(User, user_id) is None:
        raise PeopleError("not_found", "We can't find that person.")
    if wanted is Role.ADMIN:
        await refuse_last_admin(db, user_id)
    if not await revoke_role(db, user_id, wanted, event_id=event_id, revoked_by=by):
        raise PeopleError("grant_not_found", "They don't have that role any more. Nothing changed.")
    await db.flush()
    return await _found(db, user_id)
