"""/api/creator: Creator's device sign-in (RFC 8628), builder tokens and downloads.

Mounted by ``pathcreators/api/creator.py`` (the router extension point).

Creator (no cookies; the token endpoints follow RFC 8628 and RFC 6749 error bodies):

1. ``POST /api/creator/device/code``   client_id=creator → device_code, user_code, URLs
2. ``POST /api/creator/device/token``  grant_type=…device_code, device_code, client_id →
   ``authorization_pending`` / ``slow_down`` / ``access_denied`` / ``expired_token`` until
   the person decides, then the builder token (once)
3. ``GET  /api/creator/me``            Authorization: Bearer <token> → builder, team, event
4. ``POST /api/creator/logout``        Authorization: Bearer <token> → that token is revoked

The approval page (``/device`` in the web app; needs the web session, ADR-006):

* ``POST /api/creator/device/lookup``  {user_code} → who is asking, and the teams you may
  approve it for (or why you can't)
* ``POST /api/creator/device/approve`` {user_code, team_id}
* ``POST /api/creator/device/deny``    {user_code}

Your connected computers (account page, web session; X-10):

* ``GET    /api/creator/sign-ins``         your Creator sign-ins that aren't revoked
* ``DELETE /api/creator/sign-ins/{id}``    sign that computer out (every gateway drops it now)

Downloads (public; INS-01, INS-09): ``GET /api/creator/release``, ``/install.sh``,
``/install.ps1`` and ``/download/<file>``.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

import structlog
from fastapi import APIRouter, FastAPI, Request, status
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from sqlalchemy import select

from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team, TeamStatus
from pathcreators.domain.users.models import User
from pathcreators.gateway.access import revocations
from pathcreators.security.auth.dependencies import Auth, CurrentUser, Db, problem
from pathcreators.security.auth.models import AuthSession
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError
from pathcreators.security.auth.roles import Principal
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.security.device import downloads
from pathcreators.security.device.lookup import LiveToken, find_live_token
from pathcreators.security.device.mine import my_sign_ins, revoke_my_sign_in
from pathcreators.security.device.models import BuilderToken, RevokedReason
from pathcreators.security.device.schemas import (
    ApproveIn,
    BlockedOut,
    BuilderOut,
    DecisionOut,
    DeviceCodeOut,
    DeviceRequestOut,
    EventWindowOut,
    OAuthErrorOut,
    ReleaseBinaryOut,
    ReleaseOut,
    SignInOut,
    SignInsOut,
    TeamBriefOut,
    TeamChoiceOut,
    TokenOut,
    UserCodeIn,
    WhoAmIOut,
)
from pathcreators.security.device.service import (
    DeviceError,
    Issued,
    LookupError_,
    approve,
    builder_options,
    creator_client_name,
    deny,
    device_label,
    exchange,
    find_by_user_code,
    revoke_token,
    same_network,
    start_authorization,
)
from pathcreators.security.device.settings import DeviceAuthSettings, check_device_config
from pathcreators.security.device.tokens import display_user_code, normalise_user_code
from pathcreators.security.revocation import lock_user, session_predates_reset
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"
RATE_WINDOW_SECONDS = 3600
MAX_FORM_BYTES = 4096
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}

ERROR_TEXT = {
    DeviceError.AUTHORIZATION_PENDING: "Waiting for you to approve the sign-in in your browser.",
    DeviceError.SLOW_DOWN: "Asking too often; wait a little longer between tries.",
    DeviceError.ACCESS_DENIED: "The sign-in was denied in the browser, or this account can't "
    "sign in for that team any more (for example its password was reset since you approved "
    "it). Run `creator login` again.",
    DeviceError.EXPIRED_TOKEN: "The sign-in code expired before it was approved. Run "
    "`creator login` again.",
    DeviceError.INVALID_GRANT: "This sign-in request is unknown or was already used. Run "
    "`creator login` again.",
    DeviceError.INVALID_CLIENT: "Unknown client.",
}

LOOKUP_PROBLEMS = {
    LookupError_.NOT_FOUND: (
        404,
        "We can't find that code. Check it against the one in your terminal, letter by letter.",
    ),
    LookupError_.EXPIRED: (
        410,
        "That code has expired. Run creator login again in your terminal to get a new one.",
    ),
    LookupError_.USED: (
        409,
        "That code has already been used. If that wasn't you, nothing is signed in with it "
        "unless you approved it. Run creator login again to start over.",
    ),
}


def utcnow() -> datetime:
    """The clock for this module (tests replace it)."""
    return datetime.now(UTC)


@asynccontextmanager
async def device_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Refuse to start staging/production without a usable ``builder_token_pepper``."""
    settings = get_settings(DeviceAuthSettings)
    check_device_config(app.state.settings.environment, settings)
    if settings.pepper() is None:
        log.warning("device.disabled", reason="builder_token_pepper missing or too short")
    yield


router = APIRouter(prefix="/api/creator", tags=["creator"], lifespan=device_lifespan)


# --- helpers ------------------------------------------------------------------------------


def _settings() -> DeviceAuthSettings:
    return get_settings(DeviceAuthSettings)


def _base_url() -> str:
    return get_settings(AuthSettings).auth_public_base_url.rstrip("/")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _oauth_error(code: str, description: str | None, status_code: int = 400) -> JSONResponse:
    body = OAuthErrorOut(error=code, error_description=description).model_dump(exclude_none=True)
    return JSONResponse(body, status_code=status_code, headers=NO_STORE)


async def _form(request: Request) -> dict[str, str] | None:
    """The body of an OAuth request: form-encoded (RFC 6749) or JSON. ``None`` if unreadable."""
    body = await request.body()
    if len(body) > MAX_FORM_BYTES:
        return None
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    try:
        if kind == "application/json":
            data: Any = json.loads(body or b"{}")
            if not isinstance(data, dict):
                return None
            return {str(k): v for k, v in data.items() if isinstance(v, str)}
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=False, strict_parsing=False)
    except (ValueError, UnicodeDecodeError):
        return None
    return {k: v[0] for k, v in parsed.items() if v}


async def _within(auth: Auth, key: str, limit: int) -> bool:
    try:
        return await auth.limiter.hit(f"device:{key}", limit, RATE_WINDOW_SECONDS)
    except RateLimitUnavailableError:
        raise problem(
            503, "try_again_shortly", "Sign-in is busy right now. Try again in a minute."
        ) from None


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def _not_signed_in(message: str) -> JSONResponse:
    return JSONResponse(
        {"detail": {"code": "not_signed_in", "message": message}},
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": 'Bearer realm="pathcreators"', **NO_STORE},
    )


def _pepper_or_problem() -> bytes:
    pepper = _settings().pepper()
    if pepper is None:
        raise problem(
            503,
            "creator_sign_in_unavailable",
            "Creator sign-in isn't set up on this server yet. Please tell an organiser.",
        )
    return pepper


def _builder_out(user: User) -> BuilderOut:
    return BuilderOut(id=user.id, display_name=user.display_name, email=user.email)


def _event_out(event: Event) -> EventWindowOut:
    return EventWindowOut(
        id=event.id,
        name=event.name,
        window_opens_at=event.window_opens_at,
        window_closes_at=event.window_closes_at,
    )


# --- Creator: device authorization ---------------------------------------------------------


@router.post(
    "/device/code",
    response_model=DeviceCodeOut,
    responses={400: {"model": OAuthErrorOut}, 429: {"model": OAuthErrorOut}},
    summary="Start a Creator sign-in (RFC 8628 device authorization request)",
)
async def device_code(request: Request, auth: Auth, db: Db) -> Response:
    form = await _form(request)
    if form is None:
        return _oauth_error("invalid_request", "The request body can't be read.")
    if form.get("client_id") != "creator":
        return _oauth_error("invalid_client", ERROR_TEXT[DeviceError.INVALID_CLIENT], 401)
    pepper = _settings().pepper()
    if pepper is None:
        return _oauth_error(
            "temporarily_unavailable",
            "Creator sign-in isn't set up on this server yet. Please tell an organiser.",
            503,
        )
    ip = _ip(request)
    if not await _within(auth, f"start:ip:{ip}", _settings().device_start_limit_per_ip):
        return _oauth_error(
            "slow_down",
            "Too many sign-ins from this network. Wait a few minutes, then try again.",
            429,
        )
    started = await start_authorization(
        db,
        pepper=pepper,
        settings=_settings(),
        client_name=form.get("client_name"),
        device_name=form.get("device_name"),
        ip=ip,
        now=utcnow(),
    )
    await db.commit()
    shown = display_user_code(started.user_code)
    base = _base_url()
    body = DeviceCodeOut(
        device_code=started.device_code,
        user_code=shown,
        verification_uri=f"{base}/device",
        # The code rides in the fragment, so it never reaches a server log or a Referer.
        verification_uri_complete=f"{base}/device#code={shown}",
        expires_in=started.expires_in,
        interval=started.interval,
    )
    return JSONResponse(body.model_dump(), headers=NO_STORE)


@router.post(
    "/device/token",
    response_model=TokenOut,
    responses={400: {"model": OAuthErrorOut}},
    summary="Collect the builder token once the sign-in is approved (RFC 8628 §3.4)",
)
async def device_token(request: Request, auth: Auth, db: Db) -> Response:
    if not await _within(auth, f"poll:ip:{_ip(request)}", _settings().device_poll_limit_per_ip):
        return _oauth_error("slow_down", "Too many requests from this network. Wait a minute.", 429)
    form = await _form(request)
    if form is None:
        return _oauth_error("invalid_request", "The request body can't be read.")
    if form.get("grant_type") != GRANT_TYPE:
        return _oauth_error("unsupported_grant_type", f"Use grant_type={GRANT_TYPE}.")
    device_code_value = form.get("device_code")
    if not device_code_value or len(device_code_value) > 128:
        return _oauth_error("invalid_request", "device_code is missing.")
    pepper = _settings().pepper()
    if pepper is None:
        return _oauth_error("temporarily_unavailable", "Creator sign-in isn't set up yet.", 503)
    result = await exchange(
        db,
        pepper=pepper,
        settings=_settings(),
        device_code=device_code_value,
        client_id=form.get("client_id", ""),
        now=utcnow(),
    )
    if not isinstance(result, Issued):
        await db.commit()  # the poll time and any slow_down interval are state
        status_code = 401 if result is DeviceError.INVALID_CLIENT else 400
        return _oauth_error(result.value, ERROR_TEXT[result], status_code)
    user = await db.get(User, result.row.user_id)
    team = await db.get(Team, result.choice.team_id)
    event = await db.get(Event, result.choice.event_id)
    if user is None or team is None or event is None:  # pragma: no cover - FKs cascade
        raise problem(409, "gone", "That account or team no longer exists.")
    body = TokenOut(
        access_token=result.token,
        expires_in=max(0, int((result.choice.access_ends_at - utcnow()).total_seconds())),
        expires_at=result.row.expires_at,
        access_ends_at=result.choice.access_ends_at,
        builder=_builder_out(user),
        team=TeamBriefOut(id=team.id, name=team.name, status=team.status),
        event=_event_out(event),
    )
    await db.commit()
    await revocations.announce(db)  # tokens replaced at the per-builder limit
    return JSONResponse(body.model_dump(mode="json"), headers=NO_STORE)


# --- Creator: with a builder token ---------------------------------------------------------


async def _token_row(request: Request, db: Db) -> LiveToken | JSONResponse:
    token = _bearer(request)
    if token is None:
        return _not_signed_in("This computer isn't signed in. Run `creator login`.")
    pepper = _settings().pepper()
    if pepper is None:
        return _not_signed_in("Creator sign-in isn't set up on this server yet.")
    row = await find_live_token(db, pepper, token, now=utcnow(), grace=_settings().grace())
    if row is None:
        return _not_signed_in(
            "Your sign-in isn't valid any more (it expired, was signed out, or your team "
            "changed). Run `creator login` to sign in again."
        )
    return row


@router.get(
    "/me",
    response_model=WhoAmIOut,
    responses={401: {"description": "No valid builder token"}},
    summary="Who this builder token belongs to (`creator whoami`)",
)
async def whoami(request: Request, db: Db) -> Response:
    live = await _token_row(request, db)
    if isinstance(live, JSONResponse):
        return live
    row = live.row
    found = (
        await db.execute(
            select(User, Team, Event, Membership.is_builder)
            .select_from(BuilderToken)
            .join(User, User.id == BuilderToken.user_id)
            .join(Team, Team.id == BuilderToken.team_id)
            .join(Event, Event.id == BuilderToken.event_id)
            .outerjoin(
                Membership,
                (Membership.team_id == BuilderToken.team_id)
                & (Membership.user_id == BuilderToken.user_id),
            )
            .where(BuilderToken.id == row.id)
        )
    ).one()
    user, team, event, is_builder = found
    body = WhoAmIOut(
        builder=_builder_out(user),
        team=TeamBriefOut(id=team.id, name=team.name, status=team.status),
        event=_event_out(event),
        token_id=row.id,
        signed_in_at=row.created_at,
        expires_at=row.expires_at,
        access_ends_at=live.access_ends_at,
        client_name=row.client_name,
        device_name=row.device_name,
        ai_access=bool(is_builder) and team.status == TeamStatus.APPROVED.value,
    )
    return JSONResponse(body.model_dump(mode="json"), headers=NO_STORE)


@router.post(
    "/logout",
    status_code=204,
    responses={401: {"description": "No valid builder token"}},
    summary="Revoke this builder token (`creator logout`)",
)
async def logout(request: Request, db: Db) -> Response:
    live = await _token_row(request, db)
    if isinstance(live, JSONResponse):
        return live
    row = live.row
    await revoke_token(
        db,
        row,
        reason=RevokedReason.SIGNED_OUT,
        now=utcnow(),
        actor=audit.Actor.user(row.user_id),
    )
    await db.commit()
    await revocations.announce(db)  # every gateway replica drops it now, not in 45 s
    return Response(status_code=204, headers=NO_STORE)


# --- the approval page (web session) -------------------------------------------------------


async def _pending(
    request: Request, auth: Auth, db: Db, user: CurrentUser, user_code: str, *, lock: bool
) -> Any:
    pepper = _pepper_or_problem()
    settings = _settings()
    ip = _ip(request)
    within_user = await _within(
        auth, f"verify:user:{user.user_id}", settings.device_verify_limit_per_user
    )
    within_ip = await _within(auth, f"verify:ip:{ip}", settings.device_verify_limit_per_ip)
    if not (within_user and within_ip):
        raise problem(
            429,
            "too_many_attempts",
            "Too many codes tried. Wait a while, then run creator login again for a fresh code.",
        )
    code = normalise_user_code(user_code)
    if code is None:
        status_code, message = LOOKUP_PROBLEMS[LookupError_.NOT_FOUND]
        raise problem(status_code, LookupError_.NOT_FOUND.value, message)
    row = await find_by_user_code(db, pepper, code, now=utcnow(), for_update=lock)
    if isinstance(row, LookupError_):
        status_code, message = LOOKUP_PROBLEMS[row]
        raise problem(status_code, row.value, message)
    return pepper, code, row


@router.post(
    "/device/lookup",
    response_model=DeviceRequestOut,
    summary="Show a pending Creator sign-in to the signed-in person",
)
async def device_lookup(
    body: UserCodeIn, request: Request, auth: Auth, db: Db, user: CurrentUser
) -> DeviceRequestOut:
    pepper, code, row = await _pending(request, auth, db, user, body.user_code, lock=False)
    choices, blocked = await builder_options(
        db,
        user.user_id,
        now=utcnow(),
        grace=_settings().grace(),
        hard_cap=_settings().hard_cap(),
    )
    return DeviceRequestOut(
        user_code=display_user_code(code),
        client_name=row.client_name,
        device_name=row.device_name,
        requested_at=row.created_at,
        expires_at=row.expires_at,
        same_network=same_network(row, pepper, _ip(request)),
        teams=[TeamChoiceOut(**vars(c)) for c in choices],
        blocked=[BlockedOut(**vars(b)) for b in blocked],
    )


async def _locked_session(db: Db, user: CurrentUser) -> datetime:
    """Lock the account row first (the lock order in ``pathcreators.security.revocation``) and
    check, inside this transaction, that the session deciding still exists and started after
    the account's last password reset or reclaim. Returns when that session started."""
    reset_at = await lock_user(db, user.user_id)
    session = (
        await db.execute(
            select(AuthSession)
            .where(AuthSession.id == user.session_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if session is None or session_predates_reset(reset_at, session.created_at):
        raise problem(401, "not_signed_in", "Sign in to PathCreators to continue.")
    return session.created_at


@router.post(
    "/device/approve",
    response_model=DecisionOut,
    summary="Approve a Creator sign-in for one of your teams",
)
async def device_approve(
    body: ApproveIn, request: Request, auth: Auth, db: Db, user: CurrentUser
) -> DecisionOut:
    session_started = await _locked_session(db, user)
    _, _, row = await _pending(request, auth, db, user, body.user_code, lock=True)
    now = utcnow()
    choices, _ = await builder_options(
        db, user.user_id, now=now, grace=_settings().grace(), hard_cap=_settings().hard_cap()
    )
    choice = next((c for c in choices if c.team_id == body.team_id), None)
    if choice is None:
        raise problem(
            403,
            "not_a_builder",
            "Only builders on an approved team can connect a computer, and only for their own "
            "team. Check your team page.",
        )
    await approve(
        db, row, user_id=user.user_id, choice=choice, now=now, session_created_at=session_started
    )
    await db.commit()
    return DecisionOut(status="approved", team_name=choice.team_name, event_name=choice.event_name)


@router.post(
    "/device/deny", response_model=DecisionOut, summary="Deny a Creator sign-in you didn't start"
)
async def device_deny(
    body: UserCodeIn, request: Request, auth: Auth, db: Db, user: CurrentUser
) -> DecisionOut:
    session_started = await _locked_session(db, user)
    _, _, row = await _pending(request, auth, db, user, body.user_code, lock=True)
    await deny(db, row, user_id=user.user_id, now=utcnow(), session_created_at=session_started)
    await db.commit()
    return DecisionOut(status="denied")


# --- your connected computers (account page, web session) ---------------------------------


async def _sign_ins(db: Db, user: Principal) -> SignInsOut:
    found = await my_sign_ins(db, user.user_id, now=utcnow(), grace=_settings().grace())
    return SignInsOut(
        sign_ins=[
            SignInOut(
                id=s.token.id,
                client_name=creator_client_name(s.token.client_name),
                device_name=device_label(s.token.device_name),
                team=TeamBriefOut(id=s.token.team_id, name=s.team_name, status=s.team_status),
                event_id=s.token.event_id,
                event_name=s.event_name,
                created_at=s.token.created_at,
                last_used_at=s.last_used_at,
                access_ends_at=s.access_ends_at,
                active=s.active,
            )
            for s in found
        ]
    )


@router.get(
    "/sign-ins",
    response_model=SignInsOut,
    summary="Your Creator sign-ins: the computers connected with a builder token",
)
async def read_sign_ins(db: Db, user: CurrentUser) -> JSONResponse:
    out = await _sign_ins(db, user)
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)


@router.delete(
    "/sign-ins/{token_id}",
    response_model=SignInsOut,
    summary="Sign one of your computers out of Creator; answers the sign-ins left",
    responses={404: {"description": "No such sign-in of yours"}},
)
async def revoke_sign_in(token_id: uuid.UUID, db: Db, user: CurrentUser) -> JSONResponse:
    revoked = await revoke_my_sign_in(db, user.user_id, token_id, now=utcnow())
    if revoked is None:
        await db.rollback()
        raise problem(404, "not_found", "We can't find that sign-in. It may be signed out already.")
    await db.commit()
    if revoked:
        log.info("device.sign_in_revoked_from_web", token_id=str(token_id))
        await revocations.announce(db)  # every gateway replica drops it now, not in 45 s
    out = await _sign_ins(db, user)
    return JSONResponse(out.model_dump(mode="json"), headers=NO_STORE)


# --- downloads -----------------------------------------------------------------------------


def _release() -> downloads.Release | None:
    settings = _settings()
    folder = downloads.resolve_folder(
        settings.release_path(), "creator", settings.creator_release_version
    )
    return downloads.load_release(folder)


@router.get(
    "/release", response_model=ReleaseOut, summary="The Creator release and install commands"
)
async def release_info() -> ReleaseOut:
    release = _release()
    settings = _settings()
    key = downloads.load_signing_key(settings.creator_signing_public_key)
    if release is None or key is None:
        return ReleaseOut(available=False)
    try:
        version = downloads.expected_version(release, settings.creator_release_version)
    except downloads.ScriptUnavailableError:
        return ReleaseOut(available=False)
    base = f"{_base_url()}/api/creator"
    return ReleaseOut(
        available=True,
        version=version,
        unix_command=f"curl -fsSL {base}/install.sh | sh",
        windows_command=f"irm {base}/install.ps1 | iex",
        checksums_url=f"{base}/download/{downloads.SUMS}",
        signature_url=f"{base}/download/{downloads.SIGNATURE}",
        signing_key_url=f"{base}/signing-key.pem",
        binaries=[
            ReleaseBinaryOut(
                name=f.name,
                os=f.os or "",
                arch=f.arch or "",
                sha256=f.sha256,
                url=f"{base}/download/{f.name}",
            )
            for f in release.binaries
        ],
    )


def _script(name: str, media_type: str) -> Response:
    release = _release()
    headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
    if release is None:
        message = "Creator downloads are not ready on this server yet. Please tell an organiser."
        return PlainTextResponse(
            downloads.refusal_script(name, message), 503, headers=headers, media_type=media_type
        )
    try:
        text = downloads.render_script(
            release,
            name,
            base_url=_base_url(),
            signing_key=_settings().creator_signing_public_key,
            pinned_version=_settings().creator_release_version,
        )
    except downloads.ScriptUnavailableError as error:
        log.error("device.install_script_unavailable", script=name, reason=str(error))
        message = "Creator downloads are not ready on this server yet. Please tell an organiser."
        return PlainTextResponse(
            downloads.refusal_script(name, message), 503, headers=headers, media_type=media_type
        )
    return PlainTextResponse(text, headers=headers, media_type=media_type)


@router.get("/install.sh", response_class=PlainTextResponse, summary="macOS / Linux installer")
async def install_sh() -> Response:
    return _script("install.sh", "text/x-shellscript")


@router.get("/install.ps1", response_class=PlainTextResponse, summary="Windows installer")
async def install_ps1() -> Response:
    return _script("install.ps1", "text/plain")


@router.get(
    "/signing-key.pem",
    response_class=PlainTextResponse,
    responses={404: {"description": "No signing key is configured"}},
    summary="The public key that signs Creator releases (to check a download by hand)",
)
async def signing_key() -> Response:
    key = downloads.load_signing_key(_settings().creator_signing_public_key)
    if key is None:
        raise problem(404, "not_found", "No Creator signing key is configured on this server.")
    return PlainTextResponse(
        key.pem + "\n", media_type="application/x-pem-file", headers={"Cache-Control": "no-cache"}
    )


@router.get(
    "/download/{name}",
    response_class=FileResponse,
    responses={404: {"description": "Not part of the current release"}},
    summary="A file of the current Creator release",
)
async def download(name: str) -> Response:
    release = _release()
    path = release.path_of(name) if release is not None else None
    if path is None:
        raise problem(404, "not_found", "That file isn't part of the current Creator release.")
    media = (
        "text/plain"
        if name in (downloads.SUMS, downloads.SIGNATURE)
        else "application/octet-stream"
    )
    return FileResponse(
        path,
        media_type=media,
        filename=name,
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )
