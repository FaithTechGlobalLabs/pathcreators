"""Invite links over HTTP.

For organisers (``/api/invites``, signed in, CSRF on every POST):

* ``POST /api/invites``                 make setup links; the URLs are in this answer only
* ``POST /api/invites/reset``           a password reset link for an existing account
* ``GET  /api/invites``                 the links you may see (never a token)
* ``POST /api/invites/{id}/revoke``     stop a link working

Admins may make participant and event-manager links (one event, or every event) and reset
links. Event managers may make participant links for the events they manage, and see and
revoke those, and reset links for the participants of those events (never for an admin or an
event manager). Nobody can make an admin link.

For the person with the link (anonymous forms, CSRF like the sign-in forms):

* ``POST /api/auth/invite/preview``     what the link is for; uses nothing
* ``POST /api/auth/invite/accept``      set up the account or the new password, signed in

Invalid, used, revoked and expired links all get one answer (404 ``invalid_invite``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from pathcreators.domain.events.models import Event
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import clean_display_name
from pathcreators.security.auth.dependencies import Auth, CurrentUser, Db, csrf_protect, problem
from pathcreators.security.auth.email_provider import verify_rate_key
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError
from pathcreators.security.auth.roles import Principal
from pathcreators.security.auth.router import (
    account_disabled,
    busy,
    request_meta,
    start_session,
)
from pathcreators.security.auth.schemas import SignedInOut
from pathcreators.security.auth.tokens import email_ref
from pathcreators.security.invites.models import InviteLink, InvitePurpose, InviteRole
from pathcreators.security.invites.schemas import (
    InviteLinkAcceptIn,
    InviteLinkOut,
    InviteLinkPreviewOut,
    InviteLinksCreateIn,
    InviteLinksOut,
    InviteLinkTokenIn,
    MadeInviteLinkOut,
    MadeInviteLinksOut,
    PasswordResetLinkIn,
)
from pathcreators.security.invites.service import (
    ROLE_LABELS,
    InvalidInviteError,
    InviteAccountExistsError,
    InviteAddressMismatchError,
    InviteError,
    InviteFieldError,
    InviteNotFoundError,
    LinkRow,
    MadeLink,
    accept_link,
    check_accept,
    clean_email,
    find_open_link,
    get_link,
    link_row,
    list_links,
    make_reset_link,
    make_setup_links,
    note_failed_accept,
    revoke_link,
)
from pathcreators.security.passwords import policy
from pathcreators.security.passwords.hashing import hash_password

log = structlog.get_logger(__name__)

INVITE_ISSUER = "pathcreators:invite"
"""The session issuer for a sign-in that came from using an invite link."""

admin_router = APIRouter(prefix="/api/invites", tags=["invites"])
public_router = APIRouter(prefix="/api/auth", tags=["auth"])
Csrf = Annotated[None, Depends(csrf_protect)]


def _http(error: InviteError) -> HTTPException:
    detail: dict[str, object] = {"code": error.code, "message": error.message}
    if error.field:
        detail["fields"] = {error.field: error.message}
    return HTTPException(status_code=error.status, detail=detail)


# --- who may do what ----------------------------------------------------------------------


def _is_admin(principal: Principal) -> bool:
    return Role.ADMIN in principal.roles


def _managed(principal: Principal) -> set[uuid.UUID] | None:
    """Events ``principal`` manages: None for every event, else the ids (maybe empty)."""
    if principal.has_role(Role.EVENT_MANAGER):
        return None
    return {
        g.event_id
        for g in principal.grants
        if g.role is Role.EVENT_MANAGER and g.event_id is not None
    }


def _manages_any(principal: Principal) -> bool:
    managed = _managed(principal)
    return managed is None or bool(managed)


def _manages(principal: Principal, event_id: uuid.UUID | None) -> bool:
    managed = _managed(principal)
    return event_id is not None and (managed is None or event_id in managed)


def _forbidden(message: str) -> Exception:
    return problem(status.HTTP_403_FORBIDDEN, "forbidden", message)


async def organiser(principal: CurrentUser) -> Principal:
    """An admin, or an event manager of at least one event."""
    if not (_is_admin(principal) or _manages_any(principal)):
        raise _forbidden("Only organisers can make invite links.")
    return principal


Organiser = Annotated[Principal, Depends(organiser)]


async def admin_only(principal: CurrentUser) -> Principal:
    if not _is_admin(principal):
        raise _forbidden("Only a FaithTech admin can do this.")
    return principal


Admin = Annotated[Principal, Depends(admin_only)]


def _may_see(principal: Principal, link: InviteLink) -> bool:
    if _is_admin(principal):
        return True
    return (
        link.purpose == InvitePurpose.SETUP.value
        and link.role == InviteRole.PARTICIPANT.value
        and _manages(principal, link.event_id)
    )


# --- shapes -------------------------------------------------------------------------------


def _label(role: str | None) -> str | None:
    return ROLE_LABELS[InviteRole(role)] if role else None


def _out(row: LinkRow) -> InviteLinkOut:
    link = row.link
    return InviteLinkOut(
        id=link.id,
        purpose=InvitePurpose(link.purpose).value,
        role=link.role,
        role_label=_label(link.role),
        event_id=link.event_id,
        event_name=row.event_name,
        email=link.email,
        created_by_name=row.created_by_name,
        created_at=link.created_at,
        expires_at=link.expires_at,
        used_at=link.used_at,
        used_by_name=row.used_by_name,
        revoked_at=link.revoked_at,
        status=row.status,
    )


async def _made_out(db: Db, made: MadeLink) -> MadeInviteLinkOut:
    row = await link_row(db, made.link.id)
    return MadeInviteLinkOut(**_out(row).model_dump(), url=made.url)


# --- organisers ---------------------------------------------------------------------------


@admin_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Make invite links (shown once)",
    response_model=MadeInviteLinksOut,
)
async def create_invites(
    body: InviteLinksCreateIn, principal: Organiser, auth: Auth, db: Db, response: Response
) -> MadeInviteLinksOut:
    response.headers["Cache-Control"] = "no-store"
    if not _is_admin(principal):
        if body.role != InviteRole.PARTICIPANT.value:
            raise _forbidden("Only a FaithTech admin can make links for event managers.")
        if body.event_id is None:
            raise _http(InviteFieldError("Choose the event the link is for.", field="event_id"))
        if not _manages(principal, body.event_id):
            raise _forbidden("You can only make links for events you manage.")
    try:
        made = await make_setup_links(
            db,
            key=auth.config.magic_link_key,
            base_url=auth.config.public_base_url,
            role=body.role,
            event_id=body.event_id,
            email=body.email,
            days=body.days,
            count=body.count,
            created_by=principal.user_id,
            # Event managers never learn which addresses have accounts (no enumeration).
            reveal_existing_accounts=_is_admin(principal),
        )
    except InviteError as error:
        await db.rollback()
        raise _http(error) from None
    out = [await _made_out(db, item) for item in made]
    await db.commit()
    log.info("invites.created", count=len(made), role=body.role, by=str(principal.user_id))
    return MadeInviteLinksOut(links=out)


@admin_router.post(
    "/reset",
    status_code=status.HTTP_201_CREATED,
    summary="A password reset link for an existing account (shown once). Event managers: only "
    "for participants of an event they manage",
    response_model=MadeInviteLinkOut,
)
async def create_reset_link(
    body: PasswordResetLinkIn, principal: Organiser, auth: Auth, db: Db, response: Response
) -> MadeInviteLinkOut:
    response.headers["Cache-Control"] = "no-store"
    participant_of: uuid.UUID | None = None
    if not _is_admin(principal):
        # The same check as their participant invite links.
        if body.event_id is None:
            raise _http(
                InviteFieldError("Choose the event the person takes part in.", field="event_id")
            )
        if not _manages(principal, body.event_id):
            raise _forbidden("You can only make reset links for events you manage.")
        participant_of = body.event_id
    try:
        made = await make_reset_link(
            db,
            key=auth.config.magic_link_key,
            base_url=auth.config.public_base_url,
            email=body.email,
            created_by=principal.user_id,
            participant_of=participant_of,
            managed=None if participant_of is None else _managed(principal),
        )
    except InviteError as error:
        await db.rollback()
        raise _http(error) from None
    out = await _made_out(db, made)
    await db.commit()
    log.info("invites.reset_created", by=str(principal.user_id))
    return out


@admin_router.get("", summary="Invite links you can see (never their tokens)")
async def read_invites(
    principal: Organiser,
    db: Db,
    event_id: Annotated[uuid.UUID | None, Query()] = None,
    include_closed: Annotated[bool, Query(description="Also used, revoked, expired")] = False,
) -> InviteLinksOut:
    admin = _is_admin(principal)
    if event_id is not None and not admin and not _manages(principal, event_id):
        raise _forbidden("You can only see links for events you manage.")
    if event_id is not None:
        scope: set[uuid.UUID] | None = {event_id}
    elif admin:
        scope = None
    else:
        managed = _managed(principal)
        scope = managed if managed is not None else None
    rows = await list_links(
        db,
        event_ids=scope,
        participant_only=not admin,
        open_only=not include_closed,
    )
    if not admin:
        rows = [row for row in rows if _may_see(principal, row.link)]
    return InviteLinksOut(links=[_out(row) for row in rows], can_make_manager_links=admin)


@admin_router.post("/{link_id}/revoke", summary="Stop an invite link working")
async def revoke_invite(link_id: uuid.UUID, principal: Organiser, db: Db) -> InviteLinkOut:
    try:
        link = await get_link(db, link_id)
    except InviteNotFoundError as error:
        raise _http(error) from None
    if not _may_see(principal, link):
        raise _http(InviteNotFoundError("We can't find that link."))
    await revoke_link(db, link, by=principal.user_id)
    row = await link_row(db, link.id)
    await db.commit()
    return _out(row)


# --- the person with the link -------------------------------------------------------------


async def _limit(request: Request, auth: Auth) -> None:
    """Invite pages count against the per-IP sign-in ceiling (sized for a venue NAT)."""
    try:
        allowed = await auth.limiter.hit(
            verify_rate_key(request_meta(request).ip),
            auth.config.verify_limit_per_ip,
            auth.config.rate_limit_window_seconds,
        )
    except RateLimitUnavailableError:
        raise busy() from None
    if not allowed:
        raise problem(
            429,
            "rate_limited",
            "Too many tries from this network. Wait a few minutes, then try again.",
        )


@public_router.post("/invite/preview", summary="What an invite link is for (uses nothing)")
async def preview_invite(
    body: InviteLinkTokenIn, request: Request, response: Response, auth: Auth, db: Db, _csrf: Csrf
) -> InviteLinkPreviewOut:
    response.headers["Cache-Control"] = "no-store"
    await _limit(request, auth)
    link = await find_open_link(db, auth.config.magic_link_key, body.token)
    if link is None:
        raise _http(InvalidInviteError())
    event = await db.get(Event, link.event_id) if link.event_id is not None else None
    return InviteLinkPreviewOut(
        purpose=InvitePurpose(link.purpose).value,
        email=link.email,
        role=link.role,
        role_label=_label(link.role),
        event_name=event.name if event else None,
        expires_at=link.expires_at,
        password_rules=policy.POLICY_SUMMARY,
        password_min_length=policy.MIN_LENGTH,
        password_max_length=policy.MAX_LENGTH,
    )


@public_router.post(
    "/invite/accept",
    summary="Use an invite link: set up the account or a new password, and sign in",
)
async def accept_invite(
    body: InviteLinkAcceptIn,
    request: Request,
    response: Response,
    auth: Auth,
    db: Db,
    _csrf: Csrf,
) -> SignedInOut:
    await _limit(request, auth)
    key = auth.config.magic_link_key
    link = await find_open_link(db, key, body.token)
    if link is None:
        raise _http(InvalidInviteError())
    link_id, setup, named = link.id, link.purpose == InvitePurpose.SETUP.value, link.email

    # 1. The whole form, with nothing about accounts yet (no enumeration oracle).
    fields: dict[str, str] = {}
    typed: str | None = None
    if setup:
        try:
            clean_display_name(body.name or "")
        except ValueError as exc:
            fields["name"] = (
                "Add your name, so your team knows who you are."
                if not (body.name or "").strip()
                else str(exc)
            )
        if named is None:
            try:
                typed = clean_email(body.email)
            except InviteFieldError as error:
                fields["email"] = error.message
            if typed is None and "email" not in fields:
                fields["email"] = "Add your email address."
    weak = policy.check(body.password, email=named or typed)
    if weak:
        fields["password"] = weak
    if fields:
        await db.rollback()
        first = next(iter(fields.values()))
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_fields", "message": first, "fields": fields},
        )

    # 2. Argon2, always (the same work whatever the answer below), holding no database
    # connection: the transaction ends first, so waiting for a hashing slot never ties up the
    # pool.
    await db.rollback()
    password_hash = await hash_password(body.password)

    # 3. A new short transaction: the account checks, then the link is used.
    try:
        link = await find_open_link(db, key, body.token)
        if link is None or link.id != link_id:
            raise InvalidInviteError
        try:
            address, existing = await check_accept(db, link, email=body.email)
        except (InviteAccountExistsError, InviteAddressMismatchError) as probe:
            await db.rollback()
            burned = await note_failed_accept(db, link_id)
            await db.commit()
            log.info("auth.invite.refused", link_id=str(link_id), burned=burned)
            raise probe from None
        if existing is not None and existing.disabled_at is not None:
            raise account_disabled()
        accepted = await accept_link(
            db,
            key=key,
            token=body.token,
            link_id=link_id,
            name=body.name,
            email=address,
            password_hash=password_hash,
        )
    except InviteError as error:
        await db.rollback()
        raise _http(error) from None
    except HTTPException:
        await db.rollback()
        raise
    log.info(
        "auth.invite.used",
        purpose=accepted.link.purpose,
        link_id=str(accepted.link.id),
        email_ref=email_ref(key, address),
    )
    return await start_session(
        request,
        response,
        auth,
        db,
        accepted.user,
        session_issuer=INVITE_ISSUER,
        next_path=None,
    )
