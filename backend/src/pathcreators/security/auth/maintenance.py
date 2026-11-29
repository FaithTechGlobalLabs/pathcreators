"""Housekeeping: delete expired sessions and old sign-in emails.

``purge_expired`` is the unit of work. Run it now with::

    cd backend && uv run python -m pathcreators.security.auth purge

The worker runs it hourly as the ``auth.purge_expired`` job (``pathcreators/jobs/builtin.py``,
``PATHCREATORS_JOBS_AUTH_PURGE_SECONDS``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.security.auth.email_provider import KEEP_CLOSED_FOR
from pathcreators.security.auth.models import AuthSession, SignInChallenge


@dataclass(frozen=True)
class PurgeResult:
    sessions: int
    sign_in_emails: int


async def purge_expired(
    db: AsyncSession, *, idle_seconds: int, now: datetime | None = None
) -> PurgeResult:
    """Delete sessions past their absolute or idle lifetime, and sign-in emails that expired
    more than a day ago (kept that long for support questions). Commits."""
    now = now or datetime.now(UTC)
    sessions = await db.execute(
        delete(AuthSession)
        .where(
            or_(
                AuthSession.expires_at <= now,
                AuthSession.last_seen_at <= now - timedelta(seconds=idle_seconds),
            )
        )
        .returning(AuthSession.id)
    )
    emails = await db.execute(
        delete(SignInChallenge)
        .where(SignInChallenge.expires_at < now - KEEP_CLOSED_FOR)
        .returning(SignInChallenge.id)
    )
    result = PurgeResult(len(sessions.all()), len(emails.all()))
    await db.commit()
    return result
