"""Revoked builder tokens stop working on every gateway replica at once.

Each replica caches a good token answer for ``builder_token_cache_seconds`` (45 s in the
chart). Team-wide changes reach the replicas through outbox events (``subscribers.py``), but
single-token revocations aren't events: ``creator logout``, an organiser signing a builder
out, ``python -m pathcreators.security.device revoke`` and a token replaced at the
per-builder limit. So the code that revokes calls ``note(db, ids)``, and the code that
commits calls ``await announce(db)`` afterwards, which publishes one ``token`` invalidation
per id (``invalidation.py``). Announcing only after the commit matters: a replica that looked
the token up again before the commit would cache it as live once more.

Best effort, like the outbox subscriber: without ``redis_url`` nothing is sent, and a failed
publish is logged; the caches' own lifetime still bounds the delay. Messages carry ids only.

**A forgotten ``announce`` can't leave a revoked token working:** every session's commit
(``after_commit``, registered below on SQLAlchemy's ``Session``) publishes what was noted on it,
in a task on the running loop. ``announce`` then waits for that task, so a caller that does call
it still knows the replicas were told before it answers. Without a running loop (a sync script)
or without ``redis_url``, the notes stay for ``announce``.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterable

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from pathcreators.gateway.access.invalidation import Invalidation, publish
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

_KEY = "pc_revoked_builder_tokens"
_TASKS = "pc_revoked_builder_tokens_announcing"

_in_flight: set[asyncio.Task[int]] = set()
"""Strong references to the commit hook's announcements until they finish: the event loop
keeps only weak ones, so an unreferenced task could be collected mid-flight."""


def note(db: AsyncSession, token_ids: Iterable[uuid.UUID]) -> None:
    """Remember tokens revoked in this session's transaction, for ``announce``."""
    db.info.setdefault(_KEY, set()).update(token_ids)


def pending(db: AsyncSession) -> set[uuid.UUID]:
    """Tokens noted and not yet announced."""
    return set(db.info.get(_KEY, ()))


async def announce(db: AsyncSession, *, redis: Redis | None = None) -> int:
    """Publish the tokens noted on ``db`` (call it after the commit), or wait for the commit's
    own announcement to finish. Returns how many were published."""
    tasks: list[asyncio.Task[int]] = db.info.pop(_TASKS, [])
    sent = sum([await task for task in tasks])
    token_ids = db.info.pop(_KEY, set())
    return sent + await announce_ids(token_ids, redis=redis)


@event.listens_for(Session, "after_commit")
def _announce_after_commit(session: Session) -> None:
    """Every commit that revoked builder tokens tells the replicas, whoever forgot to."""
    token_ids = session.info.get(_KEY)
    if not token_ids or get_settings().redis_url is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    session.info.pop(_KEY, None)
    task = loop.create_task(announce_ids(set(token_ids)))
    _in_flight.add(task)
    task.add_done_callback(_in_flight.discard)
    session.info.setdefault(_TASKS, []).append(task)


@event.listens_for(Session, "after_soft_rollback")
def _forget_after_rollback(session: Session, previous_transaction: object) -> None:
    """A rolled-back revocation revoked nothing."""
    if previous_transaction is not None and getattr(previous_transaction, "parent", None) is None:
        session.info.pop(_KEY, None)


async def announce_ids(token_ids: Iterable[uuid.UUID], *, redis: Redis | None = None) -> int:
    ids = sorted(set(token_ids), key=str)
    if not ids:
        return 0
    client = redis
    if client is None:
        url = get_settings().redis_url
        if url is None:
            return 0
        client = Redis.from_url(url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2)
    try:
        for token_id in ids:
            await publish(client, Invalidation("token", token_id=token_id))
        log.info("gateway.tokens_invalidated", count=len(ids))
        return len(ids)
    except (RedisError, OSError) as error:
        log.warning("gateway.token_invalidation_failed", error=type(error).__name__)
        return 0
    finally:
        if redis is None:
            await client.aclose()
