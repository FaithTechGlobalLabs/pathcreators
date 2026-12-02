"""``POST /api/auth/sign-in/password``: sign in with email and password.

* One answer for every failure that isn't a rate limit: unknown address, no password set,
  wrong password (400 ``invalid_credentials``). An unknown address still runs Argon2 against a
  dummy hash, so the time taken doesn't say whether the account exists.
* A disabled account is only revealed after the right password (403 ``account_disabled``),
  as the email sign-in does after a valid code.
* Argon2 runs with **no database connection held**: the read transaction ends before the
  hash is checked, and a new short one (account row locked) confirms the password is still
  the one checked and starts the session.
* Rate limits, counted before the password is checked: per address from one IP, per address
  from anywhere, and a per-IP ceiling sized for a venue NAT (E14.S6 R-14). Redis down:
  staging and production answer 503, like the email sign-in.
* Logs carry a keyed hash of the address, never the address or the password.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import update

from pathcreators.domain.users.identity import EMAIL_ISSUER, InvalidEmailError, normalise_email
from pathcreators.domain.users.models import User, UserIdentity
from pathcreators.security.auth.dependencies import Auth, Db, csrf_protect, problem
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError
from pathcreators.security.auth.router import (
    account_disabled,
    busy,
    request_meta,
    start_session,
)
from pathcreators.security.auth.schemas import SignedInOut
from pathcreators.security.auth.tokens import email_ref, keyed_hash
from pathcreators.security.passwords.hashing import hash_password, needs_rehash, verify_password
from pathcreators.security.passwords.schemas import PasswordSignInIn
from pathcreators.security.passwords.service import (
    credentials_for,
    lock_and_confirm,
    rehash_password,
)
from pathcreators.security.passwords.settings import PasswordSettings
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

PASSWORD_ISSUER = "pathcreators:password"  # noqa: S105 (a name, not a secret)
"""The session issuer for a password sign-in."""

router = APIRouter(prefix="/api/auth", tags=["auth"])
Csrf = Annotated[None, Depends(csrf_protect)]

WRONG = (
    "That email and password don't match. Check them and try again, or sign in with an "
    "email link instead."
)


async def _within_limits(auth: Auth, ip: str, ref: str) -> bool:
    limits = get_settings(PasswordSettings)
    window = auth.config.rate_limit_window_seconds
    requester = keyed_hash(auth.config.magic_link_key, "requester", ip).hex()[:32]
    checks = (
        (f"password:ip:{ip}", limits.auth_password_limit_per_ip),
        (f"password:email-ip:{ref}:{requester}", limits.auth_password_limit_per_email_ip),
        (f"password:email:{ref}", limits.auth_password_limit_per_email),
    )
    for key, limit in checks:
        if not await auth.limiter.hit(key, limit, window):
            return False
    return True


@router.post("/sign-in/password", summary="Sign in with email and password")
async def sign_in_with_password(
    body: PasswordSignInIn,
    request: Request,
    response: Response,
    auth: Auth,
    db: Db,
    _csrf: Csrf,
) -> SignedInOut:
    try:
        email = normalise_email(body.email)
    except InvalidEmailError:
        raise problem(
            422, "invalid_email", "That doesn't look like an email address. Check it and try again."
        ) from None
    ref = email_ref(auth.config.magic_link_key, email)
    try:
        allowed = await _within_limits(auth, request_meta(request).ip, ref)
    except RateLimitUnavailableError:
        raise busy() from None
    if not allowed:
        log.info("auth.sign_in.password_rate_limited", email_ref=ref)
        raise problem(
            429,
            "rate_limited",
            "Too many tries for this address. Wait a few minutes, then try again, or sign in "
            "with an email link instead.",
        )

    found = await credentials_for(db, email)
    stored = found.password_hash if found else None
    user_id = found.user.id if found else None
    # End the read transaction before Argon2: waiting for a hashing slot must never hold a
    # database connection (a burst of sign-ins would empty the pool for every other request).
    await db.rollback()
    if not await verify_password(stored, body.password) or user_id is None or stored is None:
        log.info("auth.sign_in.password_failed", email_ref=ref)
        raise problem(400, "invalid_credentials", WRONG)
    new_hash = await hash_password(body.password) if needs_rehash(stored) else None

    # A new short transaction, account row locked: still the password just checked?
    if not await lock_and_confirm(db, user_id, stored):
        # The owner of the address reclaimed the account (or a reset changed the password)
        # between the check and now.
        await db.rollback()
        log.info("auth.sign_in.password_changed_meanwhile", email_ref=ref)
        raise problem(400, "invalid_credentials", WRONG)
    user = await db.get_one(User, user_id, populate_existing=True)
    if user.disabled_at is not None:
        await db.rollback()
        raise account_disabled()
    if new_hash is not None:
        await rehash_password(db, user_id, new_hash)  # keeps when and how it was set
    now = datetime.now(UTC)
    user.last_sign_in_at = now
    await db.execute(
        update(UserIdentity)
        .where(UserIdentity.user_id == user_id, UserIdentity.issuer == EMAIL_ISSUER)
        .values(last_used_at=now)
    )
    log.info("auth.sign_in.verified", method="password", email_ref=ref)
    return await start_session(
        request,
        response,
        auth,
        db,
        user,
        session_issuer=PASSWORD_ISSUER,
        next_path=body.next,
    )
