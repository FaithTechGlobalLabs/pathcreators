"""Builder token → builder + team + event, for the gateways and the Creator endpoints.

The gateway (E06.S2, ``gateway/app.py``) swaps its fail-closed ``UnavailableLookups`` for this::

    from pathcreators.security.device.lookup import builder_token_verifier

    pipeline = standard_pipeline(tokens=builder_token_verifier(database.session), ...)

``BuilderTokenVerifier`` implements the access pipeline's ``TokenVerifier`` protocol:
``verify(token)`` returns ``TokenClaims`` for a live token and ``None`` for anything else
(malformed, unknown, revoked, expired).

How a token is checked:

* The token is HMAC-ed with ``builder_token_pepper`` and looked up by that digest (unique
  index). An attacker who doesn't know the pepper can't steer the digest, so the index lookup
  reveals nothing about stored tokens; the row's digest is then compared again with
  ``hmac.compare_digest``.
* Revoked tokens, tokens of disabled accounts, and tokens past their event's *current*
  window close + grace (or past their hard cap, ``expires_at``) never match. Extending or
  moving the window therefore needs no new token.
* Valid answers are cached for ``builder_token_cache_seconds`` (10 s) per gateway process, so
  a revocation (sign-out, team rejected, member removed...) applies within that time. Failures
  are never cached, so a flood of bad tokens can't fill the cache.
"""

from __future__ import annotations

import hmac
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.users.models import User
from pathcreators.gateway.access.pipeline import TokenClaims
from pathcreators.security.device.models import BuilderToken
from pathcreators.security.device.settings import (
    PEPPER_SECRET,
    DeviceAuthConfigError,
    DeviceAuthSettings,
)
from pathcreators.security.device.tokens import looks_like_builder_token, token_digest
from pathcreators.settings import get_settings

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
MAX_CACHE_ENTRIES = 10_000


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class LiveToken:
    row: BuilderToken
    access_ends_at: datetime
    """When this token stops working, as the event stands now: the event's current window
    close + grace, never later than the token's hard cap (``row.expires_at``)."""


async def find_live_token(
    db: AsyncSession, pepper: bytes, token: str, *, now: datetime, grace: timedelta
) -> LiveToken | None:
    """A live token, or ``None``: malformed, unknown, revoked, past its hard cap, past its
    event's *current* window close + grace, or its builder's account is disabled."""
    if not looks_like_builder_token(token):
        return None
    digest = token_digest(pepper, token)
    found = (
        await db.execute(
            select(BuilderToken, Event.window_closes_at, User.disabled_at)
            .join(Event, Event.id == BuilderToken.event_id)
            .join(User, User.id == BuilderToken.user_id)
            .where(BuilderToken.token_hash == digest)
        )
    ).one_or_none()
    if found is None:
        return None
    row, window_closes_at, disabled_at = found
    if not hmac.compare_digest(row.token_hash, digest):
        return None
    if row.revoked_at is not None or disabled_at is not None:
        return None
    access_ends_at = min(row.expires_at, window_closes_at + grace)
    if access_ends_at <= now:
        return None
    return LiveToken(row=row, access_ends_at=access_ends_at)


def claims_of(row: BuilderToken) -> TokenClaims:
    return TokenClaims(
        token_id=row.id, builder_id=row.user_id, team_id=row.team_id, event_id=row.event_id
    )


class BuilderTokenVerifier:
    """The gateway's ``TokenVerifier``: one indexed query per token per ``ttl_seconds``."""

    def __init__(
        self,
        session: SessionFactory,
        pepper: bytes,
        *,
        grace: timedelta = timedelta(hours=1),
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        if not pepper:
            raise DeviceAuthConfigError(f"secret {PEPPER_SECRET!r} is missing")
        self._session = session
        self._pepper = pepper
        self._grace = grace
        self._ttl = ttl_seconds
        self._clock = clock
        self._now = now
        self._cache: dict[bytes, tuple[float, datetime, TokenClaims]] = {}

    def __repr__(self) -> str:  # never show the pepper
        return f"BuilderTokenVerifier(ttl_seconds={self._ttl}, cached={len(self._cache)})"

    async def verify(self, token: str) -> TokenClaims | None:
        if not looks_like_builder_token(token):
            return None
        digest = token_digest(self._pepper, token)
        hit = self._cache.get(digest)
        if hit is not None:
            fresh_until, ends_at, claims = hit
            if self._clock() < fresh_until and self._now() < ends_at:
                return claims
            self._cache.pop(digest, None)
        async with self._session() as db:
            live = await find_live_token(
                db, self._pepper, token, now=self._now(), grace=self._grace
            )
        if live is None:
            return None
        claims = claims_of(live.row)
        if self._ttl > 0:
            if len(self._cache) >= MAX_CACHE_ENTRIES:
                self._cache.clear()
            self._cache[digest] = (self._clock() + self._ttl, live.access_ends_at, claims)
        return claims

    def forget(self, token_id: uuid.UUID | None = None) -> None:
        """Drop cached answers (all, or one token's), e.g. after a revocation in-process."""
        if token_id is None:
            self._cache.clear()
            return
        for digest, (_, _, claims) in list(self._cache.items()):
            if claims.token_id == token_id:
                self._cache.pop(digest, None)


def builder_token_verifier(
    session: SessionFactory, settings: DeviceAuthSettings | None = None
) -> BuilderTokenVerifier:
    """The verifier configured from settings. Raises ``DeviceAuthConfigError`` without a
    usable ``builder_token_pepper``: the gateway should then refuse to start (or fail
    closed) rather than accept tokens it can't check."""
    settings = settings or get_settings(DeviceAuthSettings)
    pepper = settings.pepper()
    if pepper is None:
        raise DeviceAuthConfigError(
            f"secret {PEPPER_SECRET!r} is missing or too short: builder tokens can't be checked"
        )
    return BuilderTokenVerifier(
        session, pepper, grace=settings.grace(), ttl_seconds=settings.builder_token_cache_seconds
    )
