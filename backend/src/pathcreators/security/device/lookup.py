"""Builder token → builder + team + event, for the gateways and the Creator endpoints.

The gateway (E06.S2, ``gateway/app.py``) swaps its fail-closed ``UnavailableLookups`` for this::

    from pathcreators.security.device.lookup import builder_token_verifier

    pipeline = standard_pipeline(tokens=builder_token_verifier(database.session), ...)

``BuilderTokenVerifier`` implements the access pipeline's ``TokenVerifier`` protocol:
``verify(token)`` returns ``TokenClaims`` for a live token, ``ExpiredToken`` (with the event's
name) for a real, unrevoked token whose event's window closed more than the grace period ago,
and ``None`` for anything else (malformed, unknown, revoked, disabled account, or past its hard
cap while the window is still open). The gateway says "event closed" for ``ExpiredToken``
(429, no retry) and "sign in again" (401) for ``None`` (E06.S4).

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
  are never cached, so a flood of bad tokens can't fill the cache. ``forget_access`` drops one
  event's answers when its window changes (E06.S4's Redis invalidation), and an answer looked
  up before such a drop is never cached.
* Forged tokens from the internet cost the database as little as possible (E14.S6 R-26): a
  digest no row has is remembered for a minute (``LookupGate``), so neither a repeat nor the
  closed-window check (``gateway/window/closed.py``) queries for it again, and every lookup
  that does reach the database takes one of a few slots per process, so a flood can never hold
  the whole pool that quotas and usage writes also need. Envoy limits each client address in
  front of this (``routes.gatewayRateLimitPerIP``).
"""

from __future__ import annotations

import hmac
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.users.models import User
from pathcreators.gateway.access.invalidation import Invalidation
from pathcreators.gateway.access.pipeline import ExpiredToken, TokenClaims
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
LOOKUP_SLOTS = 3
"""Token lookups one process runs against the database at once (its pool is 3 + 2, R-44)."""
UNKNOWN_SECONDS = 60.0
MAX_UNKNOWN = 50_000


class LookupGate:
    """What unauthenticated traffic may cost the database, shared by every token lookup in a
    process: a bounded memory of digests no row has, and a few lookup slots (R-26).

    A digest that matched no row can't start matching later: tokens are random, and the
    device flow commits a token before it hands it out."""

    def __init__(
        self,
        *,
        slots: int = LOOKUP_SLOTS,
        unknown_seconds: float = UNKNOWN_SECONDS,
        max_unknown: int = MAX_UNKNOWN,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.slots = anyio.CapacityLimiter(slots)
        self._unknown: dict[bytes, float] = {}
        self._seconds = unknown_seconds
        self._max = max_unknown
        self._clock = clock

    def is_unknown(self, digest: bytes) -> bool:
        until = self._unknown.get(digest)
        if until is None:
            return False
        if self._clock() < until:
            return True
        self._unknown.pop(digest, None)
        return False

    def remember_unknown(self, digest: bytes) -> None:
        if len(self._unknown) >= self._max:
            self._unknown.clear()  # bounded: a flood of random tokens only resets it
        self._unknown[digest] = self._clock() + self._seconds


GATE = LookupGate()
"""The process's gate: the verifier and the closed-window lookup share it."""


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class LiveToken:
    row: BuilderToken
    access_ends_at: datetime
    """When this token stops working, as the event stands now: the event's current window
    close + grace, never later than the token's hard cap (``row.expires_at``)."""


async def check_token(
    db: AsyncSession,
    pepper: bytes,
    token: str,
    *,
    now: datetime,
    grace: timedelta,
    unknown: Callable[[bytes], None] | None = None,
) -> LiveToken | ExpiredToken | None:
    """A live token; ``ExpiredToken`` if it is real and unrevoked but its event's *current*
    window closed more than ``grace`` ago; else ``None``: malformed, unknown, revoked, its
    builder's account is disabled, or past its hard cap while the window is still open."""
    if not looks_like_builder_token(token):
        return None
    digest = token_digest(pepper, token)
    found = (
        await db.execute(
            select(BuilderToken, Event.window_closes_at, User.disabled_at, Event.name)
            .join(Event, Event.id == BuilderToken.event_id)
            .join(User, User.id == BuilderToken.user_id)
            .where(BuilderToken.token_hash == digest)
        )
    ).one_or_none()
    if found is None:
        if unknown is not None:
            unknown(digest)  # no such token at all (``LookupGate``)
        return None
    row, window_closes_at, disabled_at, event_name = found
    if not hmac.compare_digest(row.token_hash, digest):
        return None
    if row.revoked_at is not None or disabled_at is not None:
        return None
    if window_closes_at + grace <= now:
        return ExpiredToken(claims=claims_of(row), event_name=event_name)
    access_ends_at = min(row.expires_at, window_closes_at + grace)
    if access_ends_at <= now:
        return None
    return LiveToken(row=row, access_ends_at=access_ends_at)


async def find_live_token(
    db: AsyncSession, pepper: bytes, token: str, *, now: datetime, grace: timedelta
) -> LiveToken | None:
    """A live token, or ``None`` for anything else (expired ones included); ``check_token``
    says which."""
    found = await check_token(db, pepper, token, now=now, grace=grace)
    return found if isinstance(found, LiveToken) else None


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
        gate: LookupGate | None = None,
    ) -> None:
        if not pepper:
            raise DeviceAuthConfigError(f"secret {PEPPER_SECRET!r} is missing")
        self._session = session
        self._pepper = pepper
        self._grace = grace
        self._ttl = ttl_seconds
        self._clock = clock
        self._now = now
        self._gate = gate or GATE
        self._cache: dict[bytes, tuple[float, datetime, TokenClaims]] = {}
        self._generation = 0

    def __repr__(self) -> str:  # never show the pepper
        return f"BuilderTokenVerifier(ttl_seconds={self._ttl}, cached={len(self._cache)})"

    async def verify(self, token: str) -> TokenClaims | ExpiredToken | None:
        if not looks_like_builder_token(token):
            return None
        digest = token_digest(self._pepper, token)
        hit = self._cache.get(digest)
        if hit is not None:
            fresh_until, ends_at, claims = hit
            if self._clock() < fresh_until and self._now() < ends_at:
                return claims
            self._cache.pop(digest, None)
        if self._gate.is_unknown(digest):
            return None  # looked up a moment ago and no such token exists
        generation = self._generation
        async with self._gate.slots, self._session() as db:
            live = await check_token(
                db,
                self._pepper,
                token,
                now=self._now(),
                grace=self._grace,
                unknown=self._gate.remember_unknown,
            )
        if not isinstance(live, LiveToken):
            return live  # never cached
        claims = claims_of(live.row)
        if self._ttl > 0 and generation == self._generation:
            if len(self._cache) >= MAX_CACHE_ENTRIES:
                self._cache.clear()
            self._cache[digest] = (self._clock() + self._ttl, live.access_ends_at, claims)
        return claims

    def forget(
        self, token_id: uuid.UUID | None = None, *, event_id: uuid.UUID | None = None
    ) -> None:
        """Drop cached answers: all, one token's, or one event's. Lookups already running
        when this is called don't cache their answer."""
        self._generation += 1
        if token_id is None and event_id is None:
            self._cache.clear()
            return
        for digest, (_, _, claims) in list(self._cache.items()):
            if claims.token_id == token_id or claims.event_id == event_id:
                self._cache.pop(digest, None)

    def forget_access(self, change: Invalidation) -> None:
        """The gateway's Redis invalidation (E06.S4): an event's window changed, or anything."""
        if change.scope == "all":
            self.forget()
        elif change.scope == "event" and change.event_id is not None:
            self.forget(event_id=change.event_id)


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
