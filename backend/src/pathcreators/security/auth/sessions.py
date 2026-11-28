"""Server-side sessions: the browser holds an opaque token, Postgres holds its SHA-256."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.security.auth.config import AuthConfig
from pathcreators.security.auth.models import AuthSession
from pathcreators.security.auth.tokens import new_session_token, session_hash

TOUCH_INTERVAL = timedelta(minutes=5)
"""``last_seen_at`` is written at most this often, so browsing isn't a write per request."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SessionManager:
    def __init__(self, config: AuthConfig, clock: Callable[[], datetime] = _utcnow) -> None:
        self._idle = timedelta(seconds=config.session_idle_seconds)
        self._absolute = timedelta(seconds=config.session_absolute_seconds)
        self._clock = clock

    @property
    def max_age_seconds(self) -> int:
        return int(self._absolute.total_seconds())

    async def create(
        self, db: AsyncSession, user_id: uuid.UUID, issuer: str
    ) -> tuple[str, AuthSession]:
        """A new session: the token for the cookie, and the row. Does not commit."""
        token = new_session_token()
        now = self._clock()
        session = AuthSession(
            token_hash=session_hash(token),
            user_id=user_id,
            issuer=issuer,
            last_seen_at=now,
            expires_at=now + self._absolute,
        )
        db.add(session)
        await db.flush()
        return token, session

    async def resolve(self, db: AsyncSession, token: str) -> AuthSession | None:
        """The live session for ``token``, or None. Expired sessions are deleted. May write
        ``last_seen_at``; the caller commits."""
        session = (
            await db.execute(
                select(AuthSession).where(AuthSession.token_hash == session_hash(token))
            )
        ).scalar_one_or_none()
        if session is None:
            return None
        now = self._clock()
        if session.expires_at <= now or session.last_seen_at + self._idle <= now:
            await db.delete(session)
            return None
        if now - session.last_seen_at >= TOUCH_INTERVAL:
            session.last_seen_at = now
        return session

    async def revoke(self, db: AsyncSession, token: str) -> bool:
        """End one session (sign-out, or rotation at sign-in). Does not commit."""
        result = await db.execute(
            delete(AuthSession)
            .where(AuthSession.token_hash == session_hash(token))
            .returning(AuthSession.id)
        )
        return result.first() is not None

    async def revoke_all(self, db: AsyncSession, user_id: uuid.UUID) -> int:
        """End every session of a user (e.g. when the account is disabled)."""
        result = await db.execute(
            delete(AuthSession).where(AuthSession.user_id == user_id).returning(AuthSession.id)
        )
        return len(result.all())
