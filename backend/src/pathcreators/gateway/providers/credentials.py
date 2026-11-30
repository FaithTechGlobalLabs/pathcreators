"""Upstream credentials from the encrypted store (GW-04, NFR-01).

Values are opened in memory and cached for ``gateway_credential_cache_seconds`` (60 s), so the
database isn't hit per request. Nothing here logs or returns a value outside the process.

Rotation (E12.S4) reaches the gateway without a failed request:

* rotating a credential bumps the routing version, so every replica rebuilds its pool within
  about a second and the live pool calls ``forget_all`` (``live.py``): the next request opens
  the new value;
* a request that races the rotation, and is refused by the upstream because the old key was
  already revoked, is retried once on the same upstream, but only when the store now holds a
  **different** value from the one refused (``refresh``, ``pool.py``). The value a request
  used is known from ``track_use``: every value handed out is recorded, as a SHA-256 digest,
  in the dispatching task's context. A value is never retried as is.

A database blip must not take AI down (E14.S6 R-24). The cache is cleared only when the
routing version moves (``live.py``), not on every periodic reload; when the store can't be
read, the last value opened for that credential is served again; and with no such value the
failure is ours (``CredentialStoreUnavailableError``), so the pool doesn't count it against the
upstream, whose circuit would otherwise open on every replica for minutes.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from contextvars import ContextVar

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.gateway.providers.base import (
    AdapterUnavailableError,
    CredentialStoreUnavailableError,
)
from pathcreators.security.credentials import (
    CredentialNotFoundError,
    CredentialRetiredError,
    CredentialStore,
    CredentialUnreadableError,
)

log = structlog.get_logger(__name__)

STORE_ERROR_EVERY_SECONDS = 60.0
"""During a store outage every request on every key fails the same way: log it as an error
(which Sentry receives) at most once a minute per process, and as a warning otherwise."""
STALE_RETRY_SECONDS = 5.0
"""While the store is down, how long a last good value is served before trying it again."""

_used: ContextVar[dict[uuid.UUID, bytes] | None] = ContextVar(
    "pc_gw_credentials_used", default=None
)


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


@contextmanager
def track_use() -> Iterator[dict[uuid.UUID, bytes]]:
    """Record which value (as a digest) each credential had when it was handed out inside the
    block, in this task. The pool wraps each upstream call with it."""
    used: dict[uuid.UUID, bytes] = {}
    token = _used.set(used)
    try:
        yield used
    finally:
        _used.reset(token)


def _record(credential_id: uuid.UUID, value: str) -> None:
    used = _used.get()
    if used is not None:
        used[credential_id] = digest(value)


class StoreCredentialResolver:
    def __init__(
        self,
        store: CredentialStore,
        session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        ttl_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._session = session
        self._ttl = ttl_seconds
        self._clock = clock
        self._cache: dict[uuid.UUID, tuple[float, str]] = {}
        self._last_good: dict[uuid.UUID, str] = {}
        """The last value opened per credential, kept through ``forget_all``: served again
        when the store can't be read (R-24)."""
        self._lock = asyncio.Lock()
        self._store_error_at = -float("inf")

    def __repr__(self) -> str:
        return f"StoreCredentialResolver(cached={len(self._cache)})"

    def forget(self, credential_id: uuid.UUID) -> None:
        """Drop a cached value (the upstream refused it: it may have been rotated)."""
        self._cache.pop(credential_id, None)

    def forget_all(self) -> None:
        """Drop every cached value (a credential may have been rotated). The last good values
        stay, for a store outage only."""
        self._cache.clear()

    async def refresh(self, credential_id: uuid.UUID, refused: bytes | None) -> bool:
        """Open the stored value again, bypassing the cache. True only when it differs from
        ``refused`` (the digest of the value the upstream just turned down): the key was
        rotated, and one more try with the new value is worth it."""
        if refused is None:
            return False
        self._cache.pop(credential_id, None)
        try:
            value = await self.secret_for(credential_id)
        except AdapterUnavailableError:
            return False
        return digest(value) != refused

    def _store_failed(self, credential_id: uuid.UUID, error: Exception) -> None:
        now = self._clock()
        loud = now - self._store_error_at >= STORE_ERROR_EVERY_SECONDS
        if loud:
            self._store_error_at = now
        (log.error if loud else log.warning)(
            "gateway.credential_store_failed",
            credential_id=str(credential_id),
            error=type(error).__name__,
        )

    async def secret_for(self, credential_id: uuid.UUID) -> str:
        hit = self._cache.get(credential_id)
        if hit is not None and self._clock() < hit[0]:
            _record(credential_id, hit[1])
            return hit[1]
        async with self._lock:
            hit = self._cache.get(credential_id)
            if hit is not None and self._clock() < hit[0]:
                _record(credential_id, hit[1])
                return hit[1]
            try:
                async with self._session() as db:
                    secret = await self._store.reveal(db, credential_id)
            except CredentialNotFoundError:
                raise AdapterUnavailableError(
                    f"credential {credential_id} does not exist"
                ) from None
            except CredentialRetiredError:
                raise AdapterUnavailableError(f"credential {credential_id} is retired") from None
            except CredentialUnreadableError as error:
                log.error("gateway.credential_unreadable", credential_id=str(credential_id))
                raise AdapterUnavailableError(str(error)) from None
            except Exception as error:  # the database blinked
                self._store_failed(credential_id, error)
                last = self._last_good.get(credential_id)
                if last is None:
                    raise CredentialStoreUnavailableError("credential store unavailable") from None
                # Serve the last value we had (it was valid a moment ago), and look again soon.
                self._cache[credential_id] = (self._clock() + STALE_RETRY_SECONDS, last)
                _record(credential_id, last)
                return last
            value = secret.get_secret_value()
            now = self._clock()
            # Drop expired values too, so keys of removed upstreams don't linger in memory.
            for stale in [k for k, (until, _) in self._cache.items() if until <= now]:
                del self._cache[stale]
            self._cache[credential_id] = (now + self._ttl, value)
            self._last_good[credential_id] = value
            _record(credential_id, value)
            return value
