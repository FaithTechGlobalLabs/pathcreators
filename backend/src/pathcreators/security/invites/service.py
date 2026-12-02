"""Make, list, revoke, preview and use invite links.

The rules (ADR-006 amendment, X-8):

* A token is 256 bits from the OS CSPRNG. Only ``HMAC-SHA-256(magic_link_secret, token)`` is
  stored; the token is shown once, in the URL ``<public URL>/invite#token=…`` (a fragment,
  so it never reaches a server log or a ``Referer``). Nothing here logs a token or password.
* Single use: ``use_link`` is one conditional ``UPDATE … WHERE used_at IS NULL AND
  revoked_at IS NULL AND expires_at > now() RETURNING``. Of two people opening one link at
  once, exactly one gets it.
* A setup link makes a **new** account; it never takes over an address that already has one
  (``AccountExistsError``). A reset link sets the password of the one account it names.
* A setup link grants ``participant`` (nothing to store) or ``event-manager`` (for one event,
  or every event). Never ``admin``: not in ``InviteRole``, and the database refuses it.
* Who may make which link is the caller's check (``router.py`` and the admin command);
  ``check_setup_request`` holds the shape rules every caller shares.
* Every link made, revoked and used is in the audit log (ids, never the token or the email).

None of these functions commit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership
from pathcreators.domain.users.identity import InvalidEmailError, normalise_email
from pathcreators.domain.users.models import RoleGrant, User
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import (
    VOUCHED_BY_INVITE,
    AccountExistsError,
    create_invited_user,
    find_user_by_email,
    grant_role,
    identity_for_email,
)
from pathcreators.security.auth.tokens import keyed_hash, new_link_token
from pathcreators.security.device.models import RevokedReason
from pathcreators.security.invites.models import InviteLink, InvitePurpose, InviteRole
from pathcreators.security.passwords.service import PasswordSource, set_password_hash
from pathcreators.security.revocation import lock_user, revoke_all_credentials

INVITE_PATH = "/invite"
SETUP_DEFAULT_DAYS = 7
MAX_DAYS = 30
RESET_TTL = timedelta(hours=24)
MAX_LINKS_AT_ONCE = 50

ROLE_LABELS = {InviteRole.PARTICIPANT: "Participant", InviteRole.EVENT_MANAGER: "Event manager"}


def _now() -> datetime:
    return datetime.now(UTC)


class InviteError(Exception):
    """Something the person can act on: a stable ``code``, plain words, maybe a field."""

    status = 400
    code = "invalid_invite_request"

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class InvalidInviteError(InviteError):
    """Wrong, used, revoked or expired: one answer for all, so the link page is no oracle."""

    status = 404
    code = "invalid_invite"

    def __init__(self) -> None:
        super().__init__(
            "This link doesn't work any more. It may have been used already, or it expired. "
            "Ask the person who sent it for a new one."
        )


class InviteAccountExistsError(InviteError):
    status = 409
    code = "account_exists"


class NoSuchAccountError(InviteError):
    status = 404
    code = "no_account"


class NoSuchEventError(InviteError):
    status = 404
    code = "event_not_found"


class InviteNotFoundError(InviteError):
    status = 404
    code = "not_found"


class InviteFieldError(InviteError):
    status = 422
    code = "invalid_fields"


class InviteAddressMismatchError(InviteFieldError):
    """A locked link used with another address. Counts as a failed try (``note_failed_accept``)."""


def token_hash(key: bytes, token: str) -> bytes:
    return keyed_hash(key, "invite", token)


def invite_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}{INVITE_PATH}#token={token}"


def link_status(link: InviteLink, now: datetime | None = None) -> str:
    now = now or _now()
    if link.used_at is not None:
        return "used"
    if link.revoked_at is not None:
        return "revoked"
    if link.expires_at <= now:
        return "expired"
    return "open"


@dataclass(frozen=True)
class MadeLink:
    link: InviteLink
    url: str
    """Shown once. Never stored, never logged."""


def _actor(created_by: uuid.UUID | None) -> audit.Actor:
    return audit.Actor.user(created_by) if created_by else audit.Actor.system("admin-command")


def clean_email(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        return normalise_email(raw)
    except InvalidEmailError:
        raise InviteFieldError(
            "That doesn't look like an email address. Check it and try again.", field="email"
        ) from None


def check_setup_request(
    role: InviteRole | str, *, email: str | None, days: int, count: int
) -> tuple[InviteRole, str | None]:
    """Shape rules shared by the API and the admin command. Returns the role and the cleaned
    email. Raises ``InviteFieldError``."""
    if str(role) == Role.ADMIN.value:
        raise InviteFieldError(
            "Admin can't be given with a link. Use the admin command instead.", field="role"
        )
    try:
        chosen = InviteRole(role)
    except ValueError:
        raise InviteFieldError("Choose participant or event manager.", field="role") from None
    if not 1 <= days <= MAX_DAYS:
        raise InviteFieldError(f"Choose between 1 and {MAX_DAYS} days.", field="days")
    if not 1 <= count <= MAX_LINKS_AT_ONCE:
        raise InviteFieldError(
            f"Make between 1 and {MAX_LINKS_AT_ONCE} links at a time.", field="count"
        )
    address = clean_email(email)
    if chosen is InviteRole.EVENT_MANAGER and address is None:
        raise InviteFieldError(
            "Lock an event-manager link to the person's email address, so only they can use it.",
            field="email",
        )
    if address and count != 1:
        raise InviteFieldError(
            "A link locked to one email address can only be made one at a time.", field="count"
        )
    return chosen, address


async def make_setup_links(
    db: AsyncSession,
    *,
    key: bytes,
    base_url: str,
    role: InviteRole | str,
    event_id: uuid.UUID | None,
    email: str | None = None,
    days: int = SETUP_DEFAULT_DAYS,
    count: int = 1,
    created_by: uuid.UUID | None,
    reveal_existing_accounts: bool = True,
    now: datetime | None = None,
) -> list[MadeLink]:
    """Make ``count`` setup links. Raises ``InviteError`` subclasses.

    ``reveal_existing_accounts``: refuse (409) a link locked to an address that already has an
    account. Only for admins and the admin command; for an event manager the link is made
    anyway, so the answer never says which addresses have accounts, and using it is refused
    ("sign in instead") by ``check_accept``."""
    chosen, address = check_setup_request(role, email=email, days=days, count=count)
    if event_id is not None and await db.get(Event, event_id) is None:
        raise NoSuchEventError("We can't find that event.", field="event_id")
    if reveal_existing_accounts and address and await identity_for_email(db, address) is not None:
        raise InviteAccountExistsError(
            "That address already has an account. Make a password reset link for them "
            "instead, or ask them to sign in.",
            field="email",
        )
    now = now or _now()
    made: list[MadeLink] = []
    for _ in range(count):
        token = new_link_token()
        link = InviteLink(
            token_hash=token_hash(key, token),
            purpose=InvitePurpose.SETUP.value,
            role=chosen.value,
            event_id=event_id,
            email=address,
            created_by_user_id=created_by,
            expires_at=now + timedelta(days=days),
        )
        db.add(link)
        made.append(MadeLink(link, invite_url(base_url, token)))
    await db.flush()
    for item in made:
        await _audit(db, "invite.created", item.link, created_by)
    return made


async def make_reset_link(
    db: AsyncSession,
    *,
    key: bytes,
    base_url: str,
    email: str,
    created_by: uuid.UUID | None,
    participant_of: uuid.UUID | None = None,
    managed: set[uuid.UUID] | None = None,
    now: datetime | None = None,
) -> MadeLink:
    """A link that sets a new password for the account of ``email``, for 24 hours. Earlier
    open reset links for the address stop working, so only the newest one counts.

    ``participant_of``: an event manager asking (``managed``: their events, None for every
    event). The account must be a participant of that event, hold no organiser role, and have
    nothing in an event they don't manage, so a manager can never take over an admin's,
    another manager's or another event's account. Every refusal is the same answer, so the
    form says nothing about who has an account. ``accept_link`` checks all this again when the
    link is used."""
    address = clean_email(email)
    if address is None:
        raise InviteFieldError("Add the email address they sign in with.", field="email")
    user = await find_user_by_email(db, address)
    if participant_of is not None and (
        user is None or not await _resettable_participant(db, user.id, participant_of, managed)
    ):
        raise NoSuchAccountError(
            "There's no participant of this event with that address. Check the address they "
            "sign in with, or ask a FaithTech admin.",
            field="email",
        )
    if user is None:
        raise NoSuchAccountError(
            "There's no account for that address. Make a setup link for them instead.",
            field="email",
        )
    if user.disabled_at is not None:
        raise InviteFieldError(
            "That account has been turned off, so it can't get a reset link.", field="email"
        )
    now = now or _now()
    await db.execute(
        update(InviteLink)
        .where(
            InviteLink.purpose == InvitePurpose.RESET.value,
            InviteLink.email == address,
            InviteLink.used_at.is_(None),
            InviteLink.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    token = new_link_token()
    link = InviteLink(
        token_hash=token_hash(key, token),
        purpose=InvitePurpose.RESET.value,
        role=None,
        event_id=participant_of,
        email=address,
        created_by_user_id=created_by,
        expires_at=now + RESET_TTL,
    )
    db.add(link)
    await db.flush()
    await _audit(db, "invite.created", link, created_by, target_user=user.id)
    return MadeLink(link, invite_url(base_url, token))


async def managed_events(db: AsyncSession, user_id: uuid.UUID | None) -> set[uuid.UUID] | None:
    """The events ``user_id`` may act on as an organiser, from their grants now: None for every
    event (an admin, or an event manager of every event), else the ids (maybe empty)."""
    if user_id is None:
        return set()
    rows = (
        await db.execute(
            select(RoleGrant.role, RoleGrant.event_id).where(RoleGrant.user_id == user_id)
        )
    ).all()
    if any(role == Role.ADMIN.value or event is None for role, event in rows):
        return None
    return {event for role, event in rows if role == Role.EVENT_MANAGER.value and event}


async def _resettable_participant(
    db: AsyncSession,
    user_id: uuid.UUID,
    event_id: uuid.UUID,
    managed: set[uuid.UUID] | None,
) -> bool:
    """A participant of ``event_id`` (on one of its teams, or set up with a participant link
    for it) with no role grant at all, and nothing in any event outside ``managed`` (the asking
    manager's events): a manager can only reset an account that lives wholly in their events."""
    if managed is not None and event_id not in managed:
        return False
    if await db.scalar(select(RoleGrant.id).where(RoleGrant.user_id == user_id).limit(1)):
        return False
    teams = set(
        (
            await db.execute(select(Membership.event_id).where(Membership.user_id == user_id))
        ).scalars()
    )
    invited = set(
        (
            await db.execute(
                select(InviteLink.event_id).where(
                    InviteLink.used_by_user_id == user_id,
                    InviteLink.purpose == InvitePurpose.SETUP.value,
                    InviteLink.role == InviteRole.PARTICIPANT.value,
                    InviteLink.event_id.is_not(None),
                )
            )
        ).scalars()
    )
    events = {e for e in teams | invited if e is not None}
    if event_id not in events:
        return False
    return managed is None or events <= managed


async def _audit(
    db: AsyncSession,
    action: str,
    link: InviteLink,
    by: uuid.UUID | None,
    *,
    target_user: uuid.UUID | None = None,
    actor: audit.Actor | None = None,
) -> None:
    await audit.record(
        db,
        actor=actor or _actor(by),
        action=action,
        target_type="invite_link",
        target_id=link.id,
        event_id=link.event_id,
        details={
            "purpose": link.purpose,
            "role": link.role,
            "scope": "event" if link.event_id else "every-event",
            "locked_to_address": link.email is not None,
            "expires_at": link.expires_at,
            **({"user_id": target_user} if target_user else {}),
        },
    )


# --- listing and revoking -----------------------------------------------------------------


@dataclass(frozen=True)
class LinkRow:
    link: InviteLink
    event_name: str | None
    created_by_name: str | None
    used_by_name: str | None
    status: str


def _listing(
    event_ids: set[uuid.UUID] | None, *, participant_only: bool
) -> Select[InviteLink, str, str, str]:
    maker, user = aliased(User), aliased(User)
    query = (
        select(InviteLink, Event.name, maker.display_name, user.display_name)
        .outerjoin(Event, Event.id == InviteLink.event_id)
        .outerjoin(maker, maker.id == InviteLink.created_by_user_id)
        .outerjoin(user, user.id == InviteLink.used_by_user_id)
        .order_by(InviteLink.created_at.desc(), InviteLink.id)
    )
    if event_ids is not None:
        query = query.where(InviteLink.event_id.in_(event_ids))
    if participant_only:
        query = query.where(
            InviteLink.purpose == InvitePurpose.SETUP.value,
            InviteLink.role == InviteRole.PARTICIPANT.value,
        )
    return query


async def list_links(
    db: AsyncSession,
    *,
    event_ids: set[uuid.UUID] | None,
    participant_only: bool,
    open_only: bool,
    limit: int = 200,
    now: datetime | None = None,
) -> list[LinkRow]:
    """Links for ``event_ids`` (None: all, including links for no event). Tokens are never
    stored, so never listed."""
    now = now or _now()
    query = _listing(event_ids, participant_only=participant_only)
    if open_only:
        query = query.where(
            InviteLink.used_at.is_(None),
            InviteLink.revoked_at.is_(None),
            InviteLink.expires_at > now,
        )
    rows = (await db.execute(query.limit(limit))).all()
    return [
        LinkRow(link, event_name, maker, used_by, link_status(link, now))
        for link, event_name, maker, used_by in rows
    ]


async def link_row(db: AsyncSession, link_id: uuid.UUID, now: datetime | None = None) -> LinkRow:
    """One link with the names the console shows."""
    found = (
        await db.execute(_listing(None, participant_only=False).where(InviteLink.id == link_id))
    ).first()
    if found is None:
        raise InviteNotFoundError("We can't find that link.")
    link, event_name, maker, used_by = found
    return LinkRow(link, event_name, maker, used_by, link_status(link, now))


async def get_link(db: AsyncSession, link_id: uuid.UUID) -> InviteLink:
    link = await db.get(InviteLink, link_id)
    if link is None:
        raise InviteNotFoundError("We can't find that link.")
    return link


async def revoke_link(
    db: AsyncSession, link: InviteLink, *, by: uuid.UUID | None, now: datetime | None = None
) -> bool:
    """Stop an open link working. False if it was already used, revoked or expired."""
    now = now or _now()
    result = await db.execute(
        update(InviteLink)
        .where(
            InviteLink.id == link.id,
            InviteLink.used_at.is_(None),
            InviteLink.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .returning(InviteLink.id)
    )
    if result.first() is None:
        return False
    await db.refresh(link)
    await _audit(db, "invite.revoked", link, by)
    return True


# --- the person with the link ---------------------------------------------------------------


async def find_open_link(
    db: AsyncSession, key: bytes, token: str, now: datetime | None = None
) -> InviteLink | None:
    """The link for ``token`` if it can still be used. Uses nothing."""
    now = now or _now()
    return (
        await db.execute(
            select(InviteLink).where(
                InviteLink.token_hash == token_hash(key, token),
                InviteLink.used_at.is_(None),
                InviteLink.revoked_at.is_(None),
                InviteLink.expires_at > now,
            )
        )
    ).scalar_one_or_none()


async def use_link(
    db: AsyncSession, key: bytes, token: str, now: datetime | None = None
) -> InviteLink | None:
    """Mark the link used, atomically: of two callers at once, exactly one gets the row (the
    other waits for its row lock, then finds ``used_at`` set). None if it can't be used."""
    now = now or _now()
    link_id = (
        await db.execute(
            update(InviteLink)
            .where(
                InviteLink.token_hash == token_hash(key, token),
                InviteLink.used_at.is_(None),
                InviteLink.revoked_at.is_(None),
                InviteLink.expires_at > now,
            )
            .values(used_at=now)
            .returning(InviteLink.id)
        )
    ).scalar_one_or_none()
    if link_id is None:
        return None
    link = await db.get_one(InviteLink, link_id)
    await db.refresh(link)
    return link


@dataclass(frozen=True)
class Accepted:
    user: User
    link: InviteLink


async def _still_resettable(db: AsyncSession, link_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """A reset link an event manager made (it names their event): under the account lock, the
    account must still be one they may reset (no role since, nothing outside their events,
    and they still manage the event). Otherwise the link doesn't work: a manager can't hold a
    link while an admin promotes the person, then set the new admin's password."""
    link = (
        await db.execute(
            select(InviteLink.event_id, InviteLink.created_by_user_id).where(
                InviteLink.id == link_id
            )
        )
    ).first()
    if link is None or link.event_id is None:
        return  # an admin's (or the CLI's) reset link
    managed = await managed_events(db, link.created_by_user_id)
    if not await _resettable_participant(db, user_id, link.event_id, managed):
        raise InvalidInviteError


async def accept_link(
    db: AsyncSession,
    *,
    key: bytes,
    token: str,
    link_id: uuid.UUID,
    name: str | None,
    email: str | None,
    password_hash: str,
    now: datetime | None = None,
) -> Accepted:
    """Use ``link`` (already found open, and the inputs already checked with
    ``check_accept``) and apply it: make the account (setup) or set the new password and end
    every other session (reset). Does not commit; on any error the caller rolls back, so the
    link stays unused."""
    now = now or _now()
    # The lock order (pathcreators.security.revocation): an existing account's row before the
    # invite link's. A reset link names an existing account, so lock it first; a setup link
    # makes a new account, so there is no existing row to lock.
    planned = (
        await db.execute(
            select(InviteLink.purpose, InviteLink.email).where(InviteLink.id == link_id)
        )
    ).first()
    if planned is not None and planned.purpose == InvitePurpose.RESET.value:
        target = await find_user_by_email(db, planned.email or "")
        if target is None:
            raise InvalidInviteError
        await lock_user(db, target.id)
        await _still_resettable(db, link_id, target.id)
    used = await use_link(db, key, token, now)
    if used is None or used.id != link_id:
        raise InvalidInviteError
    if used.purpose == InvitePurpose.SETUP.value:
        address = used.email or clean_email(email)
        if address is None:
            raise InviteFieldError("Add your email address.", field="email")
        try:
            user = await create_invited_user(
                db, address, name or "", address_named_by_organiser=used.email is not None
            )
        except AccountExistsError:
            raise _account_exists() from None
        if used.role == InviteRole.EVENT_MANAGER.value:
            await grant_role(
                db,
                user.id,
                Role.EVENT_MANAGER,
                event_id=used.event_id,
                granted_by=used.created_by_user_id,
            )
    else:
        found = await find_user_by_email(db, used.email or "")
        if found is None:
            raise InvalidInviteError
        user = found
        # Locks the account first (the lock order in pathcreators.security.revocation), then
        # ends every session, Creator approval and builder token: a new password, a clean slate.
        await revoke_all_credentials(db, user.id, RevokedReason.PASSWORD_RESET, now)
        identity = await identity_for_email(db, used.email or "")
        if identity is not None and not identity.email_verified:
            # An admin sent the link, but to whom isn't proven: vouched, not verified, so
            # the address's owner can still reclaim the account by email.
            identity.email_vouched_via = identity.email_vouched_via or VOUCHED_BY_INVITE
        user.last_sign_in_at = now
    source: PasswordSource = (
        "invite_setup"
        if used.purpose == InvitePurpose.SETUP.value
        else "manager_reset"
        if used.event_id is not None
        else "admin_reset"
    )
    await set_password_hash(db, user.id, password_hash, source=source, now=now)
    used.used_by_user_id = user.id
    await db.flush()
    await _audit(db, "invite.used", used, None, actor=audit.Actor.user(user.id))
    return Accepted(user, used)


MAX_FAILED_ACCEPTS = 5
"""Tries of one link with an address that already has an account (or, for a locked link, with
another address) before the link stops working. Stops one unlocked link being used to test
which addresses have accounts."""


async def note_failed_accept(
    db: AsyncSession, link_id: uuid.UUID, now: datetime | None = None
) -> bool:
    """Count a refused try of the link; at ``MAX_FAILED_ACCEPTS`` revoke it (audited). True if
    this try used the link up. Does not commit."""
    count = (
        await db.execute(
            update(InviteLink)
            .where(InviteLink.id == link_id)
            .values(failed_attempts=InviteLink.failed_attempts + 1)
            .returning(InviteLink.failed_attempts)
        )
    ).scalar_one_or_none()
    if count is None or count < MAX_FAILED_ACCEPTS:
        return False
    burned = (
        await db.execute(
            update(InviteLink)
            .where(
                InviteLink.id == link_id,
                InviteLink.used_at.is_(None),
                InviteLink.revoked_at.is_(None),
            )
            .values(revoked_at=now or _now())
            .returning(InviteLink.id)
        )
    ).first()
    if burned is None:
        return False
    link = await db.get_one(InviteLink, link_id)
    await _audit(
        db,
        "invite.burned",
        link,
        None,
        actor=audit.Actor.system("invite-guard"),
    )
    return True


def _account_exists() -> InviteAccountExistsError:
    return InviteAccountExistsError(
        "There's already an account for this address. Sign in instead, or ask your organiser "
        "for a password reset link.",
        field="email",
    )


async def check_accept(
    db: AsyncSession, link: InviteLink, *, email: str | None
) -> tuple[str, User | None]:
    """Before the link is used: the address it will set up or reset, and for a reset the
    account. Raises ``InviteError`` (nothing is used)."""
    if link.purpose == InvitePurpose.RESET.value:
        user = await find_user_by_email(db, link.email or "")
        if user is None:
            raise InvalidInviteError
        return link.email or "", user
    typed = clean_email(email)
    if link.email is not None:
        if typed is not None and typed != link.email:
            raise InviteAddressMismatchError(
                f"This link is for {link.email}. Use that address, or ask the person who "
                "sent it for a link of your own.",
                field="email",
            )
        address = link.email
    elif typed is None:
        raise InviteFieldError("Add your email address.", field="email")
    else:
        address = typed
    if await identity_for_email(db, address) is not None:
        raise _account_exists()
    return address, None
