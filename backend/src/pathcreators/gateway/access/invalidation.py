"""Drop cached access answers on every gateway replica when access changes (EVT-03, GW-08).

The access pipeline caches the token, builder, team and window answers for
``builder_token_cache_seconds`` per process. That bound alone would already meet "within 1
minute", but a manager who closes the window or suspends someone expects it to apply *now*,
on every replica. So:

1. The API writes the change and an outbox event in one transaction (``event.updated``,
   ``access.suspended``, ``access.restored``, and the ``team.*`` membership events).
2. The outbox subscriber (``subscribers.py``) **publishes** an ``Invalidation`` on the Redis
   channel ``pc:gw:access:invalidate``.
3. Each gateway replica runs an ``AccessCacheListener``: it is subscribed to that channel and
   drops the matching cache entries (an event's window; a team's status and its builders; one
   builder; one builder token) the moment a message arrives.

Single-token revocations (``creator logout``, an organiser signing a builder out, the revoke
CLI, a token replaced at the per-builder limit) aren't outbox events: the code that revokes
notes the token ids on its session and announces them once committed (``revocations.py``),
as ``token`` invalidations.

Pub/sub delivers only to connected subscribers, so the listener drops **every** cached answer
whenever it (re)subscribes: a message missed while disconnected can't leave a stale answer.
Publishing is best effort (a failure is logged, not retried): if Redis is down the caches'
own lifetime still bounds the delay. Messages carry ids only.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

import structlog
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError

log = structlog.get_logger(__name__)

CHANNEL = "pc:gw:access:invalidate"

Scope = Literal["all", "event", "team", "builder", "token"]


@dataclass(frozen=True)
class Invalidation:
    """What changed. ``event``: an event's window; ``team``: a team's status, suspension or
    membership (and so its builders); ``builder``: one builder on one team; ``token``: one
    builder token was revoked; ``all``: anything."""

    scope: Scope
    event_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    token_id: uuid.UUID | None = None

    def encode(self) -> str:
        return json.dumps(
            {
                "scope": self.scope,
                "event_id": _str(self.event_id),
                "team_id": _str(self.team_id),
                "user_id": _str(self.user_id),
                "token_id": _str(self.token_id),
            }
        )

    @classmethod
    def decode(cls, raw: bytes | str) -> Invalidation:
        """Anything unreadable becomes ``all``: dropping too much only costs a lookup."""
        try:
            data = json.loads(raw)
            scope = data["scope"]
            if scope not in ("all", "event", "team", "builder", "token"):
                raise ValueError(scope)
            found = cls(
                scope=scope,
                event_id=_uuid(data.get("event_id")),
                team_id=_uuid(data.get("team_id")),
                user_id=_uuid(data.get("user_id")),
                token_id=_uuid(data.get("token_id")),
            )
        except (ValueError, TypeError, KeyError):
            return EVERYTHING
        needs = {
            "event": found.event_id,
            "team": found.team_id,
            "builder": found.team_id,
            "token": found.token_id,
        }
        if scope != "all" and needs[scope] is None:
            return EVERYTHING
        if scope == "builder" and found.user_id is None:
            return EVERYTHING
        return found


EVERYTHING = Invalidation("all")


def _str(value: uuid.UUID | None) -> str | None:
    return None if value is None else str(value)


def _uuid(value: Any) -> uuid.UUID | None:
    return None if value is None else uuid.UUID(str(value))


@runtime_checkable
class ForgetsAccess(Protocol):
    """A cache in the access pipeline that can drop what an invalidation is about."""

    def forget_access(self, change: Invalidation) -> None: ...


class _ForgetAll:
    """Wraps a cache that only knows ``forget()`` (E06.S1's token verifier): an event change
    or a reconnect clears it; teams and builders are answered by the other steps."""

    def __init__(self, forget: Callable[[], None]) -> None:
        self._forget = forget

    def forget_access(self, change: Invalidation) -> None:
        if change.scope in ("all", "event"):
            self._forget()


class _ForgetsTokens:
    """Adds the ``token`` scope to a token cache whose ``forget`` takes ``token_id`` (E06.S1's
    verifier): a revoked token is dropped at once; everything else goes to the cache."""

    def __init__(self, target: Any, inner: ForgetsAccess) -> None:
        self._target = target
        self._inner = inner

    def forget_access(self, change: Invalidation) -> None:
        if change.scope == "token":
            self._target.forget(token_id=change.token_id)
        else:
            self._inner.forget_access(change)


def _takes_token_id(forget: Callable[..., Any]) -> bool:
    try:
        return "token_id" in inspect.signature(forget).parameters
    except (TypeError, ValueError):
        return False


def caches_of(pipeline: Any) -> list[ForgetsAccess]:
    """The caches behind an ``AccessPipeline``'s steps (token verifier, closed tokens,
    directories, window source), each able to ``forget_access``, each once."""
    found: list[ForgetsAccess] = []
    seen: set[int] = set()
    for step in getattr(pipeline, "steps", []):
        for attr in ("verifier", "closed", "directory", "windows"):
            target = getattr(step, attr, None)
            if target is None or id(target) in seen:
                continue
            seen.add(id(target))
            cache: ForgetsAccess | None = None
            forget = getattr(target, "forget", None)
            if isinstance(target, ForgetsAccess):
                cache = target
            elif callable(forget):
                cache = _ForgetAll(forget)
            if cache is None:
                continue
            if callable(forget) and _takes_token_id(forget):
                cache = _ForgetsTokens(target, cache)
            found.append(cache)
    return found


async def publish(redis: Redis, change: Invalidation, *, channel: str = CHANNEL) -> int:
    """Send ``change`` to every listening gateway. Returns how many received it."""
    received: int = await redis.publish(channel, change.encode())
    return received


class AccessCacheListener:
    """One per gateway process: listens on ``channel`` and applies each message to ``caches``.

    ``start()`` returns once the first subscription is live (or after ``ready_timeout``, if
    Redis is down: the gateway still starts, and the listener keeps trying)."""

    def __init__(
        self,
        redis: Redis,
        caches: Iterable[ForgetsAccess],
        *,
        channel: str = CHANNEL,
        retry_seconds: float = 1.0,
        ping_seconds: float = 15.0,
    ) -> None:
        self._redis = redis
        self._caches = list(caches)
        self._channel = channel
        self._retry = retry_seconds
        self._ping = ping_seconds
        self._task: asyncio.Task[None] | None = None
        self.subscribed = asyncio.Event()
        self.applied = 0
        """Messages applied so far (for tests and the start log)."""

    @classmethod
    def for_pipeline(cls, redis: Redis, pipeline: Any, **kwargs: Any) -> AccessCacheListener:
        return cls(redis, caches_of(pipeline), **kwargs)

    def apply(self, change: Invalidation) -> None:
        for cache in self._caches:
            try:
                cache.forget_access(change)
            except Exception as error:
                log.error("gateway.access_forget_failed", error=type(error).__name__)

    async def start(self, *, ready_timeout: float = 2.0) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="access-cache-listener")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.subscribed.wait(), ready_timeout)

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _run(self) -> None:
        while True:
            try:
                await self._listen()
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as error:
                self.subscribed.clear()
                log.warning("gateway.access_listener_down", error=type(error).__name__)
                await asyncio.sleep(self._retry)
            except Exception as error:
                self.subscribed.clear()
                log.error("gateway.access_listener_failed", error=type(error).__name__)
                await asyncio.sleep(self._retry)

    async def _listen(self) -> None:
        pubsub = self._redis.pubsub()
        try:
            await pubsub.subscribe(self._channel)
            # Whatever was published while we weren't listening is lost: start clean.
            self.apply(EVERYTHING)
            self.subscribed.set()
            log.info("gateway.access_listener_subscribed", channel=self._channel)
            loop = asyncio.get_running_loop()
            next_ping = loop.time() + self._ping
            heard = loop.time()
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message is not None:
                    heard = loop.time()
                    if message.get("type") == "message":
                        change = Invalidation.decode(message["data"])
                        self.apply(change)
                        self.applied += 1
                        log.info("gateway.access_cache_dropped", scope=change.scope)
                now = loop.time()
                if now - heard > 2 * self._ping + 2:
                    # Pings go unanswered: the connection is dead without having said so.
                    raise RedisConnectionError("no answer to pub/sub pings")
                if now >= next_ping:
                    await pubsub.ping()
                    next_ping = now + self._ping
        finally:
            with contextlib.suppress(RedisError, OSError):
                await pubsub.aclose()
