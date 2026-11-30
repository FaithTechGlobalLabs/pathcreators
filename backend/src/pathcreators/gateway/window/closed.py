"""Builder tokens an event's close revoked, for the gateways' token step (E13.S1, CLS-03).

Once an event's AI window has been closed for longer than the grace period, the close job
(``close.py``) revokes every builder token of the event. E06.S1's verifier treats a revoked
token like an unknown one (``None``: "sign in again", 401), which would be wrong twice over:
signing in again doesn't help, and Claude Code retries a 401 for minutes. So, for a token the
verifier refused, the token step asks ``DbClosedTokens.closed_token``:

* revoked by a close and the window **still closed**: ``ExpiredToken``, "event closed" (429,
  no retry), for as long as the token row exists;
* revoked by a close and the window **extended since**: ``SignedOutAtClose``. Revoked tokens
  never come back (E06.S1), so the builder is told to run ``creator login`` (429, no retry);
* revoked before the close for a reason the builder didn't choose (an organiser's sign-out,
  removal from the team, the team rejected or withdrawn, a newer sign-in): ``RevokedToken``,
  so the builder reads why at once (429, no retry) instead of Claude Code retrying a 401 for
  minutes (found in the E15.S2 pilot);
* anything else, ``creator logout`` included: ``None``, and the request stays a 401.

A disabled account's token is never explained (it stays a 401). The token is looked up by its
peppered HMAC like the verifier does, then compared again in constant time. Answers that
explain a token are cached for ``ttl_seconds`` (the verifier's cache time); a refusal isn't,
so a flood of bad tokens can't fill the cache. ``forget_access`` drops an event's answers
when its window changes (E06.S4's Redis invalidation).

``DbEventWindows`` (``source.py``) answers through one of these, so ``standard_pipeline``
picks it up for every gateway built on the database window source: the AI gateway today, the
design gateway (E10) tomorrow.
"""

from __future__ import annotations

import hmac
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain.events.models import Event
from pathcreators.domain.users.models import User
from pathcreators.gateway.access.cache import VersionedCache
from pathcreators.gateway.access.invalidation import Invalidation
from pathcreators.gateway.access.pipeline import (
    REVOKED_MESSAGES,
    ExpiredToken,
    RevokedToken,
    SignedOutAtClose,
    TokenClaims,
)
from pathcreators.gateway.window.models import ClosedBuilderToken
from pathcreators.security.device.lookup import GATE, LookupGate
from pathcreators.security.device.models import BuilderToken
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.security.device.tokens import looks_like_builder_token, token_digest
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
MAX_CACHE_ENTRIES = 10_000


@dataclass(frozen=True)
class _Closed:
    claims: TokenClaims
    event_name: str
    window_closes_at: datetime
    revoked_reason: str | None = None
    """Set when the token was revoked before (not by) the event's close."""


def _configured_pepper() -> bytes | None:
    return get_settings(DeviceAuthSettings).pepper()


class DbClosedTokens:
    def __init__(
        self,
        session: SessionFactory,
        *,
        pepper: Callable[[], bytes | None] = _configured_pepper,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
        gate: LookupGate | None = None,
    ) -> None:
        self._session = session
        self._pepper = pepper
        self._gate = gate or GATE
        self._cache: VersionedCache[bytes, _Closed] = VersionedCache(ttl_seconds, clock)

    def __repr__(self) -> str:  # never show the pepper
        return "DbClosedTokens()"

    async def closed_token(
        self, token: str, now: datetime
    ) -> ExpiredToken | SignedOutAtClose | RevokedToken | None:
        if not looks_like_builder_token(token):
            return None
        pepper = self._pepper()
        if pepper is None:  # the verifier can't check tokens either: it fails closed
            return None
        digest = token_digest(pepper, token)
        found, closed = self._cache.get(digest)
        if not found or closed is None:
            ticket = self._cache.ticket()
            closed = await self._lookup(digest)
            if closed is None:
                return None  # never cached
            if len(self._cache) >= MAX_CACHE_ENTRIES:
                self._cache.drop()
                ticket = self._cache.ticket()
            self._cache.put(digest, closed, ticket)
        if closed.revoked_reason is not None:
            log.info(
                "gateway.token_revoked",
                event_id=str(closed.claims.event_id),
                reason=closed.revoked_reason,
            )
            return RevokedToken(
                claims=closed.claims, event_name=closed.event_name, reason=closed.revoked_reason
            )
        log.info("gateway.token_revoked_at_close", event_id=str(closed.claims.event_id))
        if now >= closed.window_closes_at:
            return ExpiredToken(claims=closed.claims, event_name=closed.event_name)
        return SignedOutAtClose(claims=closed.claims, event_name=closed.event_name)

    async def _lookup(self, digest: bytes) -> _Closed | None:
        if self._gate.is_unknown(digest):
            return None  # the verifier just found no such token: no second query (R-26)
        async with self._gate.slots, self._session() as db:
            row = (
                await db.execute(
                    select(
                        BuilderToken,
                        Event.name,
                        Event.window_closes_at,
                        ClosedBuilderToken.token_id.is_not(None),
                    )
                    .outerjoin(ClosedBuilderToken, ClosedBuilderToken.token_id == BuilderToken.id)
                    .join(Event, Event.id == BuilderToken.event_id)
                    .join(User, User.id == BuilderToken.user_id)
                    .where(
                        BuilderToken.token_hash == digest,
                        User.disabled_at.is_(None),
                        or_(
                            ClosedBuilderToken.token_id.is_not(None),
                            BuilderToken.revoked_at.is_not(None),
                        ),
                    )
                )
            ).one_or_none()
        if row is None:
            return None
        token, name, closes_at, by_close = row
        reason = None if by_close else token.revoked_reason
        if not by_close and reason not in REVOKED_MESSAGES:
            return None  # creator logout, or no reason recorded: stays a 401
        if not hmac.compare_digest(token.token_hash, digest):
            return None
        claims = TokenClaims(
            token_id=token.id,
            builder_id=token.user_id,
            team_id=token.team_id,
            event_id=token.event_id,
        )
        return _Closed(
            claims=claims, event_name=name, window_closes_at=closes_at, revoked_reason=reason
        )

    def forget_access(self, change: Invalidation) -> None:
        if change.scope == "all":
            self._cache.drop()
        elif change.scope == "event" and change.event_id is not None:
            event_id: uuid.UUID = change.event_id
            self._cache.drop_values(keep=lambda closed: closed.claims.event_id != event_id)
