"""Tell every gateway replica that access changed (outbox subscriber, EVT-03, GW-08).

Publishes an ``Invalidation`` on Redis (``invalidation.py``) for:

* ``event.updated``: the event's window may have moved (close early, extend, an edit);
* ``event.access_closed``: the close job revoked the event's builder tokens (E13.S1), so
  cached token answers for it go at once;
* ``access.suspended`` / ``access.restored``: a team or a builder (E06.S4);
* ``team.rejected`` / ``team.withdrawn`` / ``team.member_left`` / ``team.member_removed`` /
  ``team.builder_changed``: the team's status or its builders changed (E05.S4).

Best effort: without ``redis_url`` (local without Redis) it does nothing, and a failed publish
is logged, not raised, so the outbox never retries it (by the first retry the caches' own
lifetime has nearly run out) and never holds back later events of the same aggregate.
"""

from __future__ import annotations

import uuid
from typing import Any

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.access.invalidation import EVERYTHING, Invalidation, publish
from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

SUBSCRIBER_NAME = "gateway-access-caches"
TYPES = (
    "event.updated",
    "event.access_closed",
    "access.suspended",
    "access.restored",
    "team.rejected",
    "team.withdrawn",
    "team.member_left",
    "team.member_removed",
    "team.builder_changed",
)


def _id(payload: dict[str, Any], key: str) -> uuid.UUID | None:
    value = payload.get(key)
    return None if value is None else uuid.UUID(str(value))


def invalidation_for(event: DomainEvent) -> Invalidation:
    payload = dict(event.payload)
    try:
        if event.type.startswith("event."):
            return Invalidation("event", event_id=_id(payload, "event_id"))
        team_id = _id(payload, "team_id")
        user_id = _id(payload, "user_id")
        if event.type.startswith("access.") and user_id is not None:
            return Invalidation("builder", team_id=team_id, user_id=user_id)
        return Invalidation("team", team_id=team_id)
    except ValueError:
        return EVERYTHING


@subscriber(*TYPES, name=SUBSCRIBER_NAME)
async def drop_gateway_caches(db: AsyncSession, event: DomainEvent) -> None:
    url = get_settings().redis_url
    if url is None:
        return
    change = invalidation_for(event)
    client = Redis.from_url(url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2)
    try:
        received = await publish(client, change)
        log.info(
            "gateway.access_invalidated", type=event.type, scope=change.scope, replicas=received
        )
    except (RedisError, OSError) as error:
        log.warning(
            "gateway.access_invalidation_failed", type=event.type, error=type(error).__name__
        )
    finally:
        await client.aclose()
