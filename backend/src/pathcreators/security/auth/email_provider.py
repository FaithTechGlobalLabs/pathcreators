"""The email magic-link + 6-digit code identity provider (ADR-006).

* One email carries a link and a code. Both are single-use, work for 15 minutes, and are
  stored only as HMAC-SHA-256 keyed with ``magic_link_secret``. Using either closes both,
  and signing in closes every other open email for that address.
* A new email replaces earlier unused ones **from the same requester** (IP). Someone else
  asking for emails for your address can't cancel the one you are about to use.
* Codes are limited per address+IP and per address (across emails) per window, and each
  email's code stops after ``auth_code_max_attempts`` wrong tries. Its link keeps working,
  so guessing can't lock the owner out. (ADR-006 "Accepted risks".)
* Emails are limited per address+IP and, much higher, per address. Code and link attempts
  are limited per IP. (Sign-in requests per IP are limited by the router.)
* ``start`` behaves the same for every address: it never says whether an account exists.
* Rate-limit store down: raises ``RateLimitUnavailableError`` in staging/production.
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.domain.users.identity import (
    EMAIL_ISSUER,
    InvalidEmailError,
    VerifiedIdentity,
    normalise_email,
)
from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates
from pathcreators.security.auth.config import AuthConfig
from pathcreators.security.auth.identity import (
    CodeProof,
    Failure,
    FailureReason,
    LinkProof,
    Proof,
    RequestMeta,
    StartResult,
)
from pathcreators.security.auth.models import SignInChallenge
from pathcreators.security.auth.ratelimit import RateLimiter
from pathcreators.security.auth.tokens import (
    email_ref,
    keyed_hash,
    new_code,
    new_link_token,
)

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.security.auth", "email_templates")
LINK_PATH = "/sign-in/link"
KEEP_CLOSED_FOR = timedelta(days=1)
MAX_OPEN_CHECKED = 5
"""A code is compared with at most this many open emails for the address (newest first)."""
_CODE = re.compile(r"^\d{6}$")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def verify_rate_key(ip: str) -> str:
    return f"verify:ip:{ip}"


def mask_email(email: str) -> str:
    """``bisharah@example.org`` -> ``b***@example.org``: enough to recognise, not to harvest."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


class EmailMagicLinkProvider:
    issuer = EMAIL_ISSUER

    def __init__(
        self,
        config: AuthConfig,
        database: Database,
        email: EmailService,
        limiter: RateLimiter,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._config = config
        self._database = database
        self._email = email
        self._limiter = limiter
        self._clock = clock

    def _link_hash(self, token: str) -> bytes:
        return keyed_hash(self._config.magic_link_key, "link", token)

    def _code_hash(self, email: str, code: str) -> bytes:
        return keyed_hash(self._config.magic_link_key, "code", f"{email}:{code}")

    def _ref(self, email: str) -> str:
        return email_ref(self._config.magic_link_key, email)

    def _requester(self, ip: str) -> str:
        return keyed_hash(self._config.magic_link_key, "requester", ip).hex()[:32]

    def link_url(self, token: str) -> str:
        # The token rides in the fragment: browsers never send it to a server or in a
        # Referer header, and the page that reads it only signs in after a button press.
        return f"{self._config.public_base_url}{LINK_PATH}#token={token}"

    async def _within(self, key: str, limit: int) -> bool:
        return await self._limiter.hit(key, limit, self._config.rate_limit_window_seconds)

    async def start(
        self,
        email: str,
        meta: RequestMeta,
        *,
        next_path: str | None = None,
        purpose: Literal["sign_in", "delete_account"] = "sign_in",
    ) -> StartResult:
        email = normalise_email(email)
        ref, requester = self._ref(email), self._requester(meta.ip)
        config = self._config
        if not await self._within(
            f"start:email-ip:{ref}:{requester}", config.start_limit_per_email_ip
        ) or not await self._within(f"start:email:{ref}", config.start_limit_per_email):
            # Same response as a sent email; the address just gets nothing new.
            log.info("auth.sign_in.email_rate_limited", email_ref=ref)
            return StartResult(sent=False)

        token, code = new_link_token(), new_code()
        now = self._clock()
        async with self._database.session() as db:
            # One sign-in at a time per address, so two quick requests can't both stay open.
            await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(email))))
            await db.execute(
                update(SignInChallenge)
                .where(
                    SignInChallenge.email == email,
                    SignInChallenge.requester_ref == requester,
                    SignInChallenge.closed_at.is_(None),
                )
                .values(closed_at=now, closed_reason="superseded")
            )
            await db.execute(
                delete(SignInChallenge).where(
                    SignInChallenge.email == email,
                    SignInChallenge.expires_at < now - KEEP_CLOSED_FOR,
                )
            )
            db.add(
                SignInChallenge(
                    email=email,
                    link_token_hash=self._link_hash(token),
                    code_hash=self._code_hash(email, code),
                    next_path=next_path,
                    requester_ref=requester,
                    expires_at=now + timedelta(seconds=config.sign_in_ttl_seconds),
                )
            )
            await db.commit()

        try:
            # Deleting an account: its own subject and words, so the code isn't mistaken for a
            # sign-in (#21).
            await self._email.send_template(
                TEMPLATES,
                purpose,
                to=email,
                code=code,
                link=self.link_url(token),
                minutes=config.sign_in_ttl_seconds // 60,
            )
        except EmailDeliveryError:
            # EmailService has logged it at error level and counted it.
            log.info("auth.sign_in.email_not_sent", email_ref=ref)
            return StartResult(sent=False)
        log.info("auth.sign_in.email_sent", email_ref=ref)
        return StartResult(sent=True, next_path=next_path)

    async def preview_link(self, token: str, meta: RequestMeta) -> str | None:
        if not await self._within(verify_rate_key(meta.ip), self._config.verify_limit_per_ip):
            return None
        async with self._database.session() as db:
            email = (
                await db.execute(
                    select(SignInChallenge.email).where(
                        SignInChallenge.link_token_hash == self._link_hash(token),
                        SignInChallenge.closed_at.is_(None),
                        SignInChallenge.expires_at > self._clock(),
                    )
                )
            ).scalar_one_or_none()
        return None if email is None else mask_email(email)

    async def complete(
        self, proof: Proof, meta: RequestMeta
    ) -> tuple[VerifiedIdentity, str | None] | Failure:
        if not await self._within(verify_rate_key(meta.ip), self._config.verify_limit_per_ip):
            log.info("auth.sign_in.verify_rate_limited", ip=meta.ip)
            return Failure(FailureReason.RATE_LIMITED)
        if isinstance(proof, LinkProof):
            return await self._complete_link(proof)
        return await self._complete_code(proof, meta)

    @staticmethod
    def _identity(email: str) -> VerifiedIdentity:
        return VerifiedIdentity(EMAIL_ISSUER, email, email, email_verified=True)

    @staticmethod
    async def _close_others(db: AsyncSession, email: str, now: datetime) -> None:
        await db.execute(
            update(SignInChallenge)
            .where(SignInChallenge.email == email, SignInChallenge.closed_at.is_(None))
            .values(closed_at=now, closed_reason="signed_in")
        )

    async def _complete_link(
        self, proof: LinkProof
    ) -> tuple[VerifiedIdentity, str | None] | Failure:
        now = self._clock()
        async with self._database.session() as db:
            # One conditional UPDATE: of two simultaneous clicks, exactly one wins.
            row = (
                await db.execute(
                    update(SignInChallenge)
                    .where(
                        SignInChallenge.link_token_hash == self._link_hash(proof.token),
                        SignInChallenge.closed_at.is_(None),
                        SignInChallenge.expires_at > now,
                    )
                    .values(closed_at=now, closed_reason="used")
                    .returning(SignInChallenge.email, SignInChallenge.next_path)
                )
            ).first()
            if row is not None:
                await self._close_others(db, row[0], now)
            await db.commit()
        if row is None:
            return Failure(FailureReason.INVALID)
        email, next_path = row
        log.info("auth.sign_in.verified", method="link", email_ref=self._ref(email))
        return self._identity(email), next_path

    async def _complete_code(
        self, proof: CodeProof, meta: RequestMeta
    ) -> tuple[VerifiedIdentity, str | None] | Failure:
        try:
            email = normalise_email(proof.email)
        except InvalidEmailError:
            return Failure(FailureReason.INVALID)
        code = "".join(proof.code.split())
        if not _CODE.match(code):
            return Failure(FailureReason.INVALID)

        ref, config = self._ref(email), self._config
        # Every attempt counts, across all emails for the address: per address+IP (so your
        # own tries are yours) and per address (so many IPs together still get few guesses).
        if not await self._within(
            f"code:email-ip:{ref}:{self._requester(meta.ip)}", config.code_limit_per_email_ip
        ) or not await self._within(f"code:email:{ref}", config.code_limit_per_email):
            log.info("auth.sign_in.code_rate_limited", email_ref=ref)
            return Failure(FailureReason.TOO_MANY_ATTEMPTS)

        now = self._clock()
        async with self._database.session() as db:
            candidates = (
                (
                    await db.execute(
                        select(SignInChallenge)
                        .where(
                            SignInChallenge.email == email,
                            SignInChallenge.closed_at.is_(None),
                            SignInChallenge.expires_at > now,
                            SignInChallenge.failed_attempts < config.code_max_attempts,
                        )
                        .order_by(SignInChallenge.created_at.desc())
                        .limit(MAX_OPEN_CHECKED)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            expected = self._code_hash(email, code)
            match = next(
                (c for c in candidates if hmac.compare_digest(c.code_hash, expected)), None
            )
            if match is not None:
                match.closed_at, match.closed_reason = now, "used"
                next_path = match.next_path
                await db.flush()
                await self._close_others(db, email, now)
                await db.commit()
                log.info("auth.sign_in.verified", method="code", email_ref=ref)
                return self._identity(email), next_path
            # Each email compared counts the miss, so no email gets more than
            # code_max_attempts guesses however many are open.
            for challenge in candidates:
                challenge.failed_attempts += 1
            await db.commit()
        log.info("auth.sign_in.wrong_code", email_ref=ref, compared=len(candidates))
        return Failure(FailureReason.INVALID)
