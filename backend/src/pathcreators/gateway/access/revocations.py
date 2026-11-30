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
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.access.invalidation import Invalidation, publish
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

_KEY = "pc_revoked_builder_tokens"


def note(db: AsyncSession, token_ids: Iterable[uuid.UUID]) -> None:
    """Remember tokens revoked in this session's transaction, for ``announce``."""
    db.info.setdefault(_KEY, set()).update(token_ids)


def pending(db: AsyncSession) -> set[uuid.UUID]:
    """Tokens noted and not yet announced."""
    return set(db.info.get(_KEY, ()))


async def announce(db: AsyncSession, *, redis: Redis | None = None) -> int:
    """Publish the tokens noted on ``db`` (call it after the commit). Returns how many."""
    token_ids = db.info.pop(_KEY, set())
    return await announce_ids(token_ids, redis=redis)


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
