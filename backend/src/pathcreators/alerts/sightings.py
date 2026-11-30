"""Which networks a builder token is used from, kept privately (E12.S3.T2, NFR-04, NFR-11).

**What the gateway recorded before this:** usage records (``ai_usage_records``) carry the
builder, team, event and token ids, but no client address at all, so "one token used from
many places" could not be seen.

**What is recorded now**, per AI or design gateway request (``ROUTES``) that carries a
builder-shaped token:

* the token, as the same keyed hash the token table already stores (``token_digest``),
  resolved to the token's id when written. A hash that matches no token is dropped and
  remembered for a while (``UNKNOWN_TTL_SECONDS``), so a flood of made-up tokens costs one
  lookup each, not a row or a buffer slot per request;
* the client **network**, not the address: IPv4 cut to its /24, IPv6 to its /64 (a laptop's
  address moves inside those on one Wi-Fi), as ``network_ref`` = HMAC-SHA-256 under a key
  derived from ``builder_token_pepper`` with HKDF (label ``pathcreators alerts-network v1``,
  so it is unrelated to the token hashes), shortened to 128 bits, plus the family (4 or 6),
  so an IPv4 and an IPv6 network seen in the same minute (one dual-stack computer) can count
  as one. Without the pepper the hash can't be reversed or matched against addresses;
* the minute, and how many requests came in it.

Rows are written in batches (``alerts_sighting_flush_seconds``, 5 s), never on the request
path, in chunks under Postgres's parameter limit, and deleted after
``alerts_sighting_retention_hours`` (24) by the ``alerts.token_networks`` retention policy.
At most ``MAX_NETWORKS_PER_TOKEN`` networks per token are kept per batch (enough to flag it).
Recording is best effort: a failed write is logged and dropped; it never touches a request.

**Wiring.** ``install_token_sightings(app)`` adds ``TokenSightingMiddleware`` to a gateway
app; ``gateway_middleware.py`` registers it through the gateway's middleware extension point,
so ``pathcreators.gateway.app.create_app`` installs it. The client address is
``scope["client"]``: in containers uvicorn already resolved ``X-Forwarded-For`` from the
trusted proxies only (``FORWARDED_ALLOW_IPS``, set by the chart to the pod network, where only
the Envoy proxies may connect from).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pathcreators.alerts.models import NETWORK_REF_LENGTH, TokenNetworkSighting
from pathcreators.security.device.models import BuilderToken
from pathcreators.security.device.tokens import looks_like_builder_token, token_digest

log = structlog.get_logger(__name__)

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
ROUTES = frozenset({"/v1/messages", "/v1/messages/count_tokens", "/design/mcp", "/design/mcp/"})
"""The AI routes and the design gateway's MCP endpoint (F-15): a shared token is as visible on
inspiration searches as on model calls."""
HKDF_LABEL = b"pathcreators alerts-network v1"
IPV4_NETWORK_BITS = 24
IPV6_NETWORK_BITS = 64
MAX_PENDING = 50_000
"""Distinct (token, network, minute) keys held between flushes; more are dropped and counted."""
MAX_NETWORKS_PER_TOKEN = 32
"""Distinct networks kept per token per batch: far over any threshold, bounded per token."""
UNKNOWN_TTL_SECONDS = 600.0
MAX_UNKNOWN = 10_000
WRITE_CHUNK = 1_000
"""Rows (7 parameters each) or hashes per statement, well under Postgres's 32 767."""


def network_key(pepper: bytes) -> bytes:
    """The HMAC key for network tags, derived from the pepper under its own label."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=HKDF_LABEL).derive(pepper)


def network_of(address: str) -> tuple[str, int]:
    """The network an address belongs to for counting, and its family: IPv4 /24, IPv6 /64
    (an IPv4-mapped IPv6 address counts as the IPv4 one). Anything unparsable is kept as it
    is, as family 4 (it still hashes to one network)."""
    try:
        ip = ipaddress.ip_address(address.strip().strip("[]"))
    except ValueError:
        return address.strip(), 4
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        else:
            return str(ipaddress.IPv6Network(f"{ip}/{IPV6_NETWORK_BITS}", strict=False)), 6
    return str(ipaddress.IPv4Network(f"{ip}/{IPV4_NETWORK_BITS}", strict=False)), 4


def network_ref(key: bytes, address: str) -> tuple[str, int]:
    """A non-reversible tag for the client network (``network_of``), 32 hex characters, and
    the family. ``key`` is ``network_key(pepper)``."""
    network, family = network_of(address)
    digest = hmac.new(key, network.encode(), hashlib.sha256).hexdigest()
    return digest[:NETWORK_REF_LENGTH], family


def token_from_headers(headers: list[tuple[bytes, bytes]]) -> str | None:
    """The builder token the request carries (``Authorization: Bearer`` or ``x-api-key``, as
    the gateway accepts them), if it has a builder token's shape."""
    bearer: str | None = None
    api_key: str | None = None
    for name, value in headers:
        if name == b"authorization":
            text = value.decode("latin-1")
            if text[:7].lower() == "bearer ":
                bearer = text[7:].strip()
        elif name == b"x-api-key":
            api_key = value.decode("latin-1").strip()
    for candidate in (bearer, api_key):
        if candidate and looks_like_builder_token(candidate):
            return candidate
    return None


def minute_of(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(second=0, microsecond=0)


@dataclass(frozen=True)
class _Key:
    token_hash: bytes
    network_ref: str
    family: int
    minute: datetime


def _chunks[T](items: list[T], size: int = WRITE_CHUNK) -> Iterable[list[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


class SightingRecorder:
    """Counts sightings in memory and writes them in batches.

    ``note`` is called on the request path: three HMACs and a dict update, no I/O. ``flush``
    writes what has piled up in one transaction; ``start`` runs it every ``flush_seconds``.
    ``session`` is called lazily, at flush time, so a recorder can be created before the app
    that owns the database has started.
    """

    def __init__(
        self,
        pepper: bytes,
        session: Callable[[], SessionFactory | None],
        *,
        flush_seconds: float = 5.0,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        clock: Callable[[], float] = time.monotonic,
        max_pending: int = MAX_PENDING,
    ) -> None:
        self._pepper = pepper
        self._key = network_key(pepper)
        self._session = session
        self._flush_seconds = flush_seconds
        self._now = now
        self._clock = clock
        self._max = max_pending
        self._pending: dict[_Key, int] = {}
        self._per_token: dict[bytes, set[str]] = {}
        self._unknown: OrderedDict[bytes, float] = OrderedDict()
        self._task: asyncio.Task[None] | None = None
        self._stopped = False
        """Set by ``stop()``: a request still finishing during shutdown (an MCP stream's
        last call) must not start a new timer that outlives the app's database."""
        self._lock = asyncio.Lock()
        self.dropped = 0
        self.written = 0

    def _is_unknown(self, token_hash: bytes) -> bool:
        seen = self._unknown.get(token_hash)
        if seen is None:
            return False
        if self._clock() - seen > UNKNOWN_TTL_SECONDS:
            del self._unknown[token_hash]
            return False
        return True

    def _remember_unknown(self, hashes: Iterable[bytes]) -> None:
        now = self._clock()
        for h in hashes:
            self._unknown[h] = now
            self._unknown.move_to_end(h)
        while len(self._unknown) > MAX_UNKNOWN:
            self._unknown.popitem(last=False)

    def note(self, token: str, address: str) -> None:
        token_hash = token_digest(self._pepper, token)
        if self._is_unknown(token_hash):
            return
        ref, family = network_ref(self._key, address)
        networks = self._per_token.setdefault(token_hash, set())
        if ref not in networks and len(networks) >= MAX_NETWORKS_PER_TOKEN:
            return  # already far over any threshold for this batch
        key = _Key(token_hash, ref, family, minute_of(self._now()))
        if key not in self._pending and len(self._pending) >= self._max:
            self.dropped += 1
            if self.dropped == 1 or self.dropped % 1000 == 0:
                log.warning("alerts.sightings_dropped", dropped=self.dropped)
            return
        networks.add(ref)
        self._pending[key] = self._pending.get(key, 0) + 1
        self._ensure_running()

    @property
    def pending(self) -> int:
        return len(self._pending)

    def _ensure_running(self) -> None:
        if self._stopped:
            return
        if self._task is None or self._task.done():
            with contextlib.suppress(RuntimeError):  # no running loop: flush() is called by hand
                self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._flush_seconds)
            await self.flush()

    async def flush(self) -> int:
        """Write everything noted so far. Returns the rows written (new or added to). Never
        raises: a failure is logged and those sightings are dropped."""
        async with self._lock:
            if not self._pending:
                return 0
            batch, self._pending, self._per_token = self._pending, {}, {}
            factory = self._session()
            if factory is None:
                log.warning("alerts.sightings_no_database", dropped=len(batch))
                return 0
            try:
                written, unknown = await _write(factory, batch)
            except Exception as error:
                log.error("alerts.sightings_write_failed", error=type(error).__name__)
                return 0
            self._remember_unknown(unknown)
            self.written += written
            return written

    def abandon(self) -> None:
        """Stop the timer without writing (the app ended without a clean shutdown, so its
        database may already be gone): it must not outlive the app."""
        self._stopped = True
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()

    async def stop(self) -> None:
        """Stop the timer and write what is left (gateway shutdown)."""
        self._stopped = True
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.flush()


async def _write(factory: SessionFactory, batch: dict[_Key, int]) -> tuple[int, set[bytes]]:
    """Write a batch. Returns the rows written and the token hashes that matched no token."""
    hashes = sorted({k.token_hash for k in batch})
    async with factory() as db:
        tokens: dict[bytes, Any] = {}
        for chunk in _chunks(hashes):
            for row in (
                await db.execute(
                    select(
                        BuilderToken.id,
                        BuilderToken.token_hash,
                        BuilderToken.team_id,
                        BuilderToken.event_id,
                    ).where(BuilderToken.token_hash.in_(chunk))
                )
            ).all():
                tokens[row.token_hash] = row
        rows: list[dict[str, Any]] = []
        for key, count in batch.items():
            token = tokens.get(key.token_hash)
            if token is None:
                continue  # not a real token: nothing to flag, nothing to keep
            rows.append(
                {
                    "token_id": token.id,
                    "event_id": token.event_id,
                    "team_id": token.team_id,
                    "network_ref": key.network_ref,
                    "family": key.family,
                    "minute": key.minute,
                    "requests": count,
                }
            )
        for part in _chunks(rows):
            statement = insert(TokenNetworkSighting).values(part)
            await db.execute(
                statement.on_conflict_do_update(
                    constraint="uq_token_network_sightings",
                    set_={"requests": TokenNetworkSighting.requests + statement.excluded.requests},
                )
            )
        await db.commit()
    return len(rows), set(hashes) - set(tokens)


class TokenSightingMiddleware:
    """Notes (token, client network) for every AI request, then hands it on untouched.

    Pure ASGI, so streaming responses are not buffered. On the lifespan's shutdown it writes
    what is left before the app closes its database.
    """

    def __init__(self, app: ASGIApp, recorder: SightingRecorder) -> None:
        self.app = app
        self.recorder = recorder

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            try:
                await self.app(scope, self._flush_on_shutdown(receive), send)
            finally:
                # A lifespan cancelled instead of shut down never sends lifespan.shutdown.
                self.recorder.abandon()
            return
        if scope["type"] == "http" and scope.get("path") in ROUTES:
            client = scope.get("client")
            token = token_from_headers(scope.get("headers") or [])
            if token is not None and client:
                try:
                    self.recorder.note(token, str(client[0]))
                except Exception as error:  # never break a request over bookkeeping
                    log.error("alerts.sighting_failed", error=type(error).__name__)
        await self.app(scope, receive, send)

    def _flush_on_shutdown(self, receive: Receive) -> Receive:
        async def wrapped() -> Message:
            message = await receive()
            if message.get("type") == "lifespan.shutdown":
                await self.recorder.stop()
            return message

        return wrapped


def install_token_sightings(app: Any, recorder: SightingRecorder | None = None) -> bool:
    """Add sighting recording to a gateway app (one whose lifespan sets
    ``app.state.database``). Returns False, and installs nothing, when there is no
    ``builder_token_pepper`` (the gateway can't check tokens then either)."""
    from pathcreators.alerts.settings import AlertSettings
    from pathcreators.security.device.settings import DeviceAuthSettings
    from pathcreators.settings import get_settings

    if recorder is None:
        pepper = get_settings(DeviceAuthSettings).pepper()
        if pepper is None:
            log.warning("alerts.sightings_off", reason="builder_token_pepper is not configured")
            return False

        def session() -> SessionFactory | None:
            database = getattr(app.state, "database", None)
            return database.session if database is not None else None

        recorder = SightingRecorder(
            pepper,
            session,
            flush_seconds=get_settings(AlertSettings).alerts_sighting_flush_seconds,
        )
    app.state.token_sightings = recorder
    app.add_middleware(TokenSightingMiddleware, recorder=recorder)
    return True
