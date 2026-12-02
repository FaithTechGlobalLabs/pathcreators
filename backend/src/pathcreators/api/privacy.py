"""/api/privacy: a member's own data (E14.S5, NFR-11). See ``pathcreators/privacy``.

* ``POST /api/privacy/me/export``: download everything PathCreators holds about you, as JSON.
  A POST (with the CSRF token) because it is audited and must never be cached or prefetched.
  At most ``PATHCREATORS_PRIVACY_EXPORT_LIMIT_PER_HOUR`` (3) an hour per member.
* ``GET /api/privacy/me/deletion``: can you delete your account now, and if not, what to do
  first (hand over a team, give up a role).
* ``POST /api/privacy/me/deletion/code``: email a fresh 6-digit code to your address (the
  sign-in email of ADR-006), so a deletion proves you still hold the address, not just an open
  browser.
* ``POST /api/privacy/me/deletion``: delete your account with that ``code``. The answer clears
  the session cookie: the session no longer exists.

Errors answer ``{"detail": {"code", "message"}}``; a refused deletion (409
``deletion_blocked``) adds ``blockers``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from pathcreators import outbox
from pathcreators.db.session import Database, get_database
from pathcreators.domain import audit
from pathcreators.domain.teams.service import TeamError
from pathcreators.privacy.erasure import (
    DeletionBlockedError,
    delete_account,
    deletion_blockers,
)
from pathcreators.privacy.export import build_export
from pathcreators.privacy.schemas import (
    BlockerOut,
    CodeSentOut,
    DeletedOut,
    DeletionCheckOut,
    DeletionIn,
)
from pathcreators.privacy.settings import PrivacySettings
from pathcreators.security.auth.dependencies import Auth, CurrentUser, Db, problem
from pathcreators.security.auth.identity import (
    CodeProof,
    Failure,
    FailureReason,
    IdentityProvider,
    RequestMeta,
)
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/privacy", tags=["privacy"])

Databases = Annotated[Database, Depends(get_database)]
HOUR = 3600


def _now() -> datetime:
    return datetime.now(UTC)


def _meta(request: Request) -> RequestMeta:
    ip = request.client.host if request.client else "unknown"
    return RequestMeta(ip=ip, user_agent=(request.headers.get("user-agent") or "")[:200] or None)


def _busy() -> HTTPException:
    return problem(503, "try_again_shortly", "This is busy right now. Try again in a minute.")


def _provider(auth: Auth) -> IdentityProvider:
    if auth.provider is None:
        raise _busy()
    return auth.provider


@router.post(
    "/me/export",
    summary="Download your personal data as JSON",
    response_model=dict[str, Any],
    responses={429: {"description": "Too many exports this hour (`too_many_exports`)"}},
)
async def export_my_data(user: CurrentUser, db: Db, auth: Auth) -> JSONResponse:
    limit = get_settings(PrivacySettings).privacy_export_limit_per_hour
    try:
        allowed = await auth.limiter.hit(f"privacy:export:{user.user_id}", limit, HOUR)
    except RateLimitUnavailableError:
        raise _busy() from None
    if not allowed:
        raise problem(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_exports",
            f"You can download your data {limit} times an hour. Try again later.",
        )
    document = await build_export(db, user.user_id, now=_now())
    await audit.record(
        db,
        actor=audit.Actor.user(user.user_id),
        action="account.exported",
        target_type="user",
        target_id=user.user_id,
        details={"via": "web", "sections": sorted(document)},
    )
    await db.commit()
    return JSONResponse(
        document,
        headers={
            "Content-Disposition": 'attachment; filename="pathcreators-my-data.json"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/me/deletion",
    summary="Can you delete your account now, and what to do first if not",
    response_model=DeletionCheckOut,
)
async def check_deletion(user: CurrentUser, db: Db) -> DeletionCheckOut:
    blockers = await deletion_blockers(db, user.user_id, now=_now())
    return DeletionCheckOut(
        can_delete=not blockers,
        blockers=[BlockerOut(code=b.code, message=b.message, team_id=b.team_id) for b in blockers],
    )


@router.post(
    "/me/deletion/code",
    summary="Email yourself a code to confirm deleting your account",
    response_model=CodeSentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def send_deletion_code(user: CurrentUser, request: Request, auth: Auth) -> CodeSentOut:
    try:
        await _provider(auth).start(user.email, _meta(request), purpose="delete_account")
    except RateLimitUnavailableError:
        raise _busy() from None
    return CodeSentOut()


def _code_problem(failure: Failure) -> HTTPException:
    if failure.reason is FailureReason.RATE_LIMITED:
        return problem(429, "rate_limited", "Too many tries. Wait a few minutes, then try again.")
    if failure.reason is FailureReason.TOO_MANY_ATTEMPTS:
        return problem(429, "too_many_attempts", "Too many codes were tried. Try again in an hour.")
    return problem(
        422,
        "invalid_code",
        "That code didn't work. Check it, or send a new email. Codes work once, for 15 minutes.",
    )


@router.post(
    "/me/deletion",
    summary="Delete your account and your personal data",
    response_model=DeletedOut,
    responses={409: {"description": "Hand over first (`deletion_blocked`, with `blockers`)"}},
)
async def delete_my_account(
    body: DeletionIn,
    user: CurrentUser,
    request: Request,
    db: Db,
    auth: Auth,
    database: Databases,
    response: Response,
    background: BackgroundTasks,
) -> DeletedOut:
    # Guards first, so a refused deletion doesn't use up the code.
    blockers = await deletion_blockers(db, user.user_id, now=_now())
    if not blockers:
        try:
            proved = await _provider(auth).complete(
                CodeProof(user.email, body.code), _meta(request)
            )
        except RateLimitUnavailableError:
            raise _busy() from None
        if isinstance(proved, Failure):
            raise _code_problem(proved)
    try:
        deletion = await delete_account(db, user.user_id, now=_now())
    except DeletionBlockedError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "deletion_blocked",
                "message": exc.blockers[0].message,
                "blockers": [
                    BlockerOut(code=b.code, message=b.message, team_id=b.team_id).model_dump(
                        mode="json"
                    )
                    for b in exc.blockers
                ],
            },
        ) from None
    except TeamError as exc:  # a race with a team change: nothing was deleted
        await db.rollback()
        raise problem(status.HTTP_409_CONFLICT, exc.code, exc.message) from None
    await db.commit()
    background.add_task(outbox.after_commit, database)  # team.member_left for each team
    log.info("privacy.account_deleted", pseudonym=str(deletion.pseudonym), **deletion.counts)
    config = auth.config
    response.delete_cookie(
        config.session_cookie, path="/", secure=config.cookie_secure, httponly=True, samesite="lax"
    )
    response.headers["Cache-Control"] = "no-store"
    return DeletedOut()
