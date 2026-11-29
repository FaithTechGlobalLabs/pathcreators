"""Announce that a credential changed (E12.S4). The store knows nothing about who listens.

A rotation (or a re-wrap, or retiring a credential) increments ``CREDENTIALS_VERSION_KEY`` in
Redis. The gateways watch it next to their routing version (``gateway/providers/routing.py``):
every replica rebuilds its upstream pool within about a second and drops the credential
values it had opened, so the next request is signed with the new value.

Best effort: without Redis the gateways still pick the new value up within
``gateway_credential_cache_seconds``, and a call the upstream refuses with the old key is
retried once with the new one.
"""

from __future__ import annotations

import structlog
from redis.asyncio import Redis

from pathcreators.settings import get_settings

log = structlog.get_logger(__name__)

CREDENTIALS_VERSION_KEY = "pc:credentials:version"


async def credentials_changed() -> None:
    url = get_settings().redis_url
    if url is None:
        return
    client = Redis.from_url(url.get_secret_value(), socket_timeout=1, socket_connect_timeout=1)
    try:
        await client.incr(CREDENTIALS_VERSION_KEY)
    except Exception as error:  # never fail a change that is already committed
        log.warning("credentials.notify_failed", error=type(error).__name__)
    finally:
        await client.aclose()
