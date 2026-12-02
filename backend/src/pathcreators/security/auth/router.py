"""/api/auth: sign in with an email link or code, the current session, sign out.

Mounted by ``pathcreators/api/auth.py`` (the router extension point). The web app calls:

1. ``GET  /api/auth/session``       who is signed in, plus the CSRF token for later POSTs
2. ``POST /api/auth/sign-in``       {email} -> 202 "check your email" (always the same)
3. ``POST /api/auth/sign-in/code``  {email, code} -> signed in (new session cookie)
   ``POST /api/auth/sign-in/link/preview`` {token} -> the masked address it signs in as
   ``POST /api/auth/sign-in/link``  {token} -> signed in; the link page POSTs this after a
   button press, because mail scanners open (GET) links on their own
4. ``POST /api/auth/sign-out``

``GET /api/auth/me`` answers 401 when nobody is signed in, for clients that want the
current user or nothing (the Creator device flow approval page, E06.S1, INS-02).
"""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.users.identity import (
    EMAIL_ISSUER,
    InvalidEmailError,
    VerifiedIdentity,
    normalise_email,
)
from pathcreators.domain.users.models import User, UserIdentity
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import (
    UserDisabledError,
    get_or_create_user,
    grants_of,
    set_display_name,
)
from pathcreators.gateway.access import revocations
from pathcreators.security.auth.config import AuthConfig
from pathcreators.security.auth.csrf import (
    csrf_ok,
    new_anonymous_csrf_token,
    session_csrf_token,
)
from pathcreators.security.auth.dependencies import (
    Auth,
    CurrentUser,
    Db,
    OptionalUser,
    csrf_protect,
    problem,
)
from pathcreators.security.auth.identity import (
    CodeProof,
    Failure,
    FailureReason,
    IdentityProvider,
    LinkProof,
    Proof,
    RequestMeta,
    SupportsLinkPreview,
)
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError
from pathcreators.security.auth.roles import Principal
from pathcreators.security.auth.runtime import auth_lifespan
from pathcreators.security.auth.schemas import (
    CodeIn,
    DevLoginIn,
    EventRoleOut,
    LinkIn,
    LinkPreviewOut,
    ProfileIn,
    SessionOut,
    SignedInOut,
    StartIn,
    StartOut,
    UserOut,
)
from pathcreators.security.auth.tokens import email_ref
from pathcreators.settings import Environment

log = structlog.get_logger(__name__)

DEV_ISSUER = "pathcreators:dev"
ROLE_ORDER = [Role.ADMIN, Role.EVENT_MANAGER, Role.LEADER, Role.BUILDER, Role.PARTICIPANT]

router = APIRouter(prefix="/api/auth", tags=["auth"], lifespan=auth_lifespan)
Csrf = Annotated[None, Depends(csrf_protect)]


# --- helpers ----------------------------------------------------------------------------


def safe_next_path(value: str | None) -> str | None:
    """Keep ``next`` only if it is a path on this site (no open redirects)."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return None
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in value) or value.startswith("/sign-in"):
        return None
    return value


def request_meta(request: Request) -> RequestMeta:
    ip = request.client.host if request.client else "unknown"
    return RequestMeta(ip=ip, user_agent=(request.headers.get("user-agent") or "")[:200] or None)


def busy() -> Exception:
    """The rate-limit store is down and staging/production fail closed."""
    return problem(503, "try_again_shortly", "Sign-in is busy right now. Try again in a minute.")


def _provider(auth: Auth) -> IdentityProvider:
    if auth.provider is None:
        raise problem(503, "auth_unavailable", "Sign-in isn't available right now.")
    return auth.provider


def _cookie(
    response: Response, config: AuthConfig, name: str, value: str, max_age: int | None
) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        secure=config.cookie_secure,
        httponly=True,
        samesite="lax",
    )


def _drop_cookie(response: Response, config: AuthConfig, name: str) -> None:
    response.delete_cookie(
        name, path="/", secure=config.cookie_secure, httponly=True, samesite="lax"
    )


def user_out(principal: Principal) -> UserOut:
    mine = principal.roles
    return UserOut(
        id=principal.user_id,
        email=principal.email,
        display_name=principal.display_name,
        roles=[r.value for r in ROLE_ORDER if r in mine],
        event_roles=[
            EventRoleOut(event_id=g.event_id, role=g.role.value)
            for g in principal.grants
            if g.event_id is not None
        ],
    )


def _anonymous(request: Request, response: Response, auth: Auth) -> SessionOut:
    config = auth.config
    token = request.cookies.get(config.csrf_cookie)
    if not token:
        token = new_anonymous_csrf_token()
        _cookie(response, config, config.csrf_cookie, token, None)
    return SessionOut(
        authenticated=False, user=None, csrf_token=token, dev_login=config.dev_login_enabled
    )


def account_disabled() -> Exception:
    return problem(
        403,
        "account_disabled",
        "This account has been turned off. Ask a FaithTech admin for help.",
    )


async def _sign_in(
    request: Request,
    response: Response,
    auth: Auth,
    db: Db,
    identity: VerifiedIdentity,
    *,
    session_issuer: str,
    next_path: str | None,
) -> SignedInOut:
    """Find or create the account, then start a session for it. An address proven by email
    takes back an account an invite link set up for it (X-8, ``security/invites/reclaim.py``),
    under the account row lock: the invite's password, sessions, tokens and approvals go."""
    reclaimed = False

    async def reclaim(found: UserIdentity) -> None:
        nonlocal reclaimed
        from pathcreators.security.invites.reclaim import reclaim_locked

        reclaimed = await reclaim_locked(db, found)

    proven_by_email = identity.issuer == EMAIL_ISSUER and identity.email_verified
    try:
        user = await get_or_create_user(
            db, identity, on_existing=reclaim if proven_by_email else None
        )
    except UserDisabledError:
        raise account_disabled() from None
    signed_in = await start_session(
        request, response, auth, db, user, session_issuer=session_issuer, next_path=next_path
    )
    signed_in.password_removed = reclaimed
    return signed_in


async def start_session(
    request: Request,
    response: Response,
    auth: Auth,
    db: AsyncSession,
    user: User,
    *,
    session_issuer: str,
    next_path: str | None,
) -> SignedInOut:
    """Start a brand-new session for ``user`` and commit (rotation: any session the browser
    already had is ended, so a planted session id is useless). Every way of signing in ends
    here: the email link or code, a password, an invite link, the dev login."""
    config = auth.config
    old = request.cookies.get(config.session_cookie)
    switched_from: str | None = None
    if old:
        previous = await auth.sessions.resolve(db, old)
        if previous is not None and previous.user_id != user.id:
            before = await db.get(User, previous.user_id)
            switched_from = before.display_name if before else None
        await auth.sessions.revoke(db, old)
    token, session = await auth.sessions.create(db, user.id, session_issuer)
    grants = tuple(await grants_of(db, user.id))
    await db.commit()
    # A reset link or an email reclaim revoked this account's builder tokens: every gateway
    # replica drops them now, not in 45 s.
    await revocations.announce(db)

    _cookie(response, config, config.session_cookie, token, auth.sessions.max_age_seconds)
    _drop_cookie(response, config, config.csrf_cookie)
    response.headers["Cache-Control"] = "no-store"
    principal = Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        session_id=session.id,
        issuer=session_issuer,
        grants=grants,
    )
    return SignedInOut(
        authenticated=True,
        user=user_out(principal),
        csrf_token=session_csrf_token(config, token),
        dev_login=config.dev_login_enabled,
        next=safe_next_path(next_path),
        switched_from=switched_from,
    )


def _failure(failure: Failure, kind: str) -> Exception:
    if failure.reason is FailureReason.RATE_LIMITED:
        return problem(
            429,
            "rate_limited",
            "Too many tries from this network. Wait a few minutes, then try again.",
        )
    if failure.reason is FailureReason.TOO_MANY_ATTEMPTS:
        return problem(
            400,
            "too_many_attempts",
            "Too many codes were tried for this address. Open the link in the email "
            "instead, or try again in an hour.",
        )
    if kind == "link":
        return problem(
            400,
            "invalid_link",
            "This sign-in link has expired or was already used. Ask for a new one.",
        )
    return problem(
        400,
        "invalid_code",
        "That code didn't work. Check it, or ask for a new email. Codes work once, for 15 minutes.",
    )


async def _complete(
    request: Request, response: Response, auth: Auth, db: Db, proof: Proof
) -> SignedInOut:
    try:
        result = await _provider(auth).complete(proof, request_meta(request))
    except RateLimitUnavailableError:
        raise busy() from None
    if isinstance(result, Failure):
        raise _failure(result, "link" if isinstance(proof, LinkProof) else "code")
    identity, next_path = result
    return await _sign_in(
        request, response, auth, db, identity, session_issuer=identity.issuer, next_path=next_path
    )


async def _start_quietly(
    provider: IdentityProvider,
    email: str,
    meta: RequestMeta,
    next_path: str | None,
    email_reference: str,
) -> None:
    """Runs after the response is sent, so its timing never shows whether an email went.
    Logs only the error type and a hashed reference: never the address or a traceback
    (tracebacks with locals would print it)."""
    try:
        await provider.start(email, meta, next_path=next_path)
    except Exception as exc:
        log.error("auth.sign_in.start_failed", error=type(exc).__name__, email_ref=email_reference)


# --- endpoints --------------------------------------------------------------------------


@router.get("/session", summary="Who is signed in, and the CSRF token")
async def get_session_state(
    request: Request, response: Response, auth: Auth, principal: OptionalUser
) -> SessionOut:
    response.headers["Cache-Control"] = "no-store"
    config = auth.config
    token = request.cookies.get(config.session_cookie)
    if principal is not None and token:
        return SessionOut(
            authenticated=True,
            user=user_out(principal),
            csrf_token=session_csrf_token(config, token),
            dev_login=config.dev_login_enabled,
        )
    if token:  # expired or revoked: drop it so the anonymous CSRF token applies again
        _drop_cookie(response, config, config.session_cookie)
    return _anonymous(request, response, auth)


@router.post(
    "/sign-in",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a sign-in link and code (same answer for every address)",
)
async def start_sign_in(
    body: StartIn, request: Request, background: BackgroundTasks, auth: Auth, _csrf: Csrf
) -> StartOut:
    provider = _provider(auth)
    try:
        email = normalise_email(body.email)
    except InvalidEmailError:
        raise problem(
            422, "invalid_email", "That doesn't look like an email address. Check it and try again."
        ) from None
    meta = request_meta(request)
    config = auth.config
    try:
        allowed = await auth.limiter.hit(
            f"start:ip:{meta.ip}", config.start_limit_per_ip, config.rate_limit_window_seconds
        )
    except RateLimitUnavailableError:
        raise busy() from None
    if not allowed:
        raise problem(
            429,
            "rate_limited",
            "Too many sign-in requests from this network. Wait a few minutes, then try again.",
        )
    background.add_task(
        _start_quietly,
        provider,
        email,
        meta,
        safe_next_path(body.next),
        email_ref(config.magic_link_key, email),
    )
    return StartOut()


@router.post("/sign-in/code", summary="Sign in with the 6-digit code from the email")
async def sign_in_with_code(
    body: CodeIn, request: Request, response: Response, auth: Auth, db: Db, _csrf: Csrf
) -> SignedInOut:
    return await _complete(request, response, auth, db, CodeProof(body.email, body.code))


@router.post(
    "/sign-in/link/preview", summary="Who a sign-in link signs in as (masked), without using it"
)
async def preview_link(body: LinkIn, request: Request, auth: Auth, _csrf: Csrf) -> LinkPreviewOut:
    provider = _provider(auth)
    if not isinstance(provider, SupportsLinkPreview):
        raise problem(404, "not_found", "Not Found")
    try:
        hint = await provider.preview_link(body.token, request_meta(request))
    except RateLimitUnavailableError:
        raise busy() from None
    if hint is None:
        raise problem(
            400,
            "invalid_link",
            "This sign-in link has expired or was already used. Ask for a new one.",
        )
    return LinkPreviewOut(email_hint=hint)


@router.post("/sign-in/link", summary="Sign in with the token from the email link")
async def sign_in_with_link(
    body: LinkIn, request: Request, response: Response, auth: Auth, db: Db, _csrf: Csrf
) -> SignedInOut:
    return await _complete(request, response, auth, db, LinkProof(body.token))


@router.post("/sign-out", summary="End this browser's session")
async def sign_out(
    request: Request, response: Response, auth: Auth, db: Db, _csrf: Csrf
) -> SessionOut:
    config = auth.config
    token = request.cookies.get(config.session_cookie)
    if token:
        await auth.sessions.revoke(db, token)
        await db.commit()
        _drop_cookie(response, config, config.session_cookie)
    response.headers["Cache-Control"] = "no-store"
    fresh = new_anonymous_csrf_token()
    _cookie(response, config, config.csrf_cookie, fresh, None)
    return SessionOut(
        authenticated=False, user=None, csrf_token=fresh, dev_login=config.dev_login_enabled
    )


@router.get("/me", summary="The signed-in user (401 if nobody is)")
async def get_me(user: CurrentUser) -> UserOut:
    return user_out(user)


@router.patch("/me", summary="Change your name")
async def update_me(body: ProfileIn, user: CurrentUser, db: Db) -> UserOut:
    try:
        updated = await set_display_name(db, user.user_id, body.display_name)
    except ValueError as exc:
        raise problem(422, "invalid_name", str(exc)) from None
    await db.commit()
    return user_out(
        Principal(
            user_id=user.user_id,
            email=user.email,
            display_name=updated.display_name,
            session_id=user.session_id,
            issuer=user.issuer,
            grants=user.grants,
        )
    )


@router.post("/dev-login", include_in_schema=False)
async def dev_login(
    body: DevLoginIn, request: Request, response: Response, auth: Auth, db: Db
) -> SignedInOut:
    """Local development only: sign in as any address without an email. 404 everywhere
    else, and the API refuses to start if it is switched on outside local (config.py)."""
    config = auth.config
    if not (config.dev_login_enabled and config.environment is Environment.LOCAL):
        raise problem(404, "not_found", "Not Found")
    if not csrf_ok(request, config):
        raise problem(403, "csrf_failed", "This page is out of date. Reload it, then try again.")
    try:
        email = normalise_email(body.email)
    except InvalidEmailError:
        raise problem(422, "invalid_email", "That doesn't look like an email address.") from None
    log.warning("auth.dev_login", email_ref=email_ref(config.magic_link_key, email))
    identity = VerifiedIdentity(EMAIL_ISSUER, email, email, email_verified=True)
    return await _sign_in(
        request, response, auth, db, identity, session_issuer=DEV_ISSUER, next_path=None
    )
