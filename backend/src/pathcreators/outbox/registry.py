"""Subscribers: the extension point other stories plug their reactions into.

A story reacts to a domain event by adding **one private file**, ``<feature>/subscribers.py``
(or a ``<feature>/subscribers/`` package), anywhere under ``pathcreators``::

    # backend/src/pathcreators/gateway/quota/subscribers.py   (E06.S3, for example)
    import structlog
from sqlalchemy.ext.asyncio import AsyncSession
    from pathcreators.outbox import DomainEvent, subscriber

    @subscriber("team.approved", name="quota-defaults")
    async def give_team_quota(db: AsyncSession, event: DomainEvent) -> None:
        team_id = event.payload["team_id"]
        ...  # write with ``db``; don't commit, the dispatcher does

Every module called ``subscribers`` is imported by ``load_subscribers()`` before the
dispatcher runs, so nothing central is edited. A name is the subscriber's identity in
``outbox_deliveries``: keep it stable, and unique (a second subscriber with the same name
raises ``DuplicateSubscriberError``, as the other registries do).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from importlib import import_module
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.discovery import walk_modules
from pathcreators.outbox.models import SUBSCRIBER_MAX_LENGTH, TYPE_MAX_LENGTH

log = structlog.get_logger(__name__)

EVENT_TYPE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
SUBSCRIBER_NAME = re.compile(r"^[a-z][a-z0-9_\-]*$")
MODULE_NAME = "subscribers"


@dataclass(frozen=True)
class DomainEvent:
    """What a subscriber receives: one row of ``outbox_events``."""

    id: uuid.UUID
    seq: int
    type: str
    payload: dict[str, Any]
    occurred_at: datetime
    event_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    aggregate_type: str | None = None
    aggregate_id: uuid.UUID | None = None
    attempt: int = 1
    """1 the first time; more when an earlier attempt failed."""


Handler = Callable[[AsyncSession, DomainEvent], Awaitable[None]]


@dataclass(frozen=True)
class Subscriber:
    name: str
    types: frozenset[str]
    handler: Handler = field(compare=False)


class DuplicateSubscriberError(ValueError):
    """Two different subscribers share a name."""


def check_event_type(value: str) -> str:
    if not EVENT_TYPE.match(value) or len(value) > TYPE_MAX_LENGTH:
        raise ValueError(
            f"domain event type {value!r} must be dotted lower case, e.g. team.approved"
        )
    return value


class SubscriberRegistry:
    def __init__(self) -> None:
        self._by_name: dict[str, Subscriber] = {}

    def register(self, sub: Subscriber) -> None:
        if not SUBSCRIBER_NAME.match(sub.name) or len(sub.name) > SUBSCRIBER_MAX_LENGTH:
            raise ValueError(f"subscriber name {sub.name!r} must be short and lower-case")
        if not sub.types:
            raise ValueError(f"subscriber {sub.name!r} listens to no event types")
        for type_ in sub.types:
            check_event_type(type_)
        existing = self._by_name.get(sub.name)
        if existing is not None:
            if existing.handler is sub.handler and existing.types == sub.types:
                return  # the same module imported twice
            raise DuplicateSubscriberError(f"two subscribers are called {sub.name!r}")
        self._by_name[sub.name] = sub

    def unregister(self, name: str) -> None:
        self._by_name.pop(name, None)

    def for_type(self, type_: str) -> list[Subscriber]:
        """Subscribers of ``type_``, by name (a stable order)."""
        return sorted((s for s in self._by_name.values() if type_ in s.types), key=lambda s: s.name)

    def names(self) -> list[str]:
        return sorted(self._by_name)


subscriber_registry = SubscriberRegistry()


def subscriber(*types: str, name: str) -> Callable[[Handler], Handler]:
    """Register the decorated coroutine for each of ``types``. See the module docstring."""

    def register(handler: Handler) -> Handler:
        subscriber_registry.register(Subscriber(name=name, types=frozenset(types), handler=handler))
        return handler

    return register


def register_subscriber(name: str, types: Iterable[str], handler: Handler) -> Subscriber:
    """The same as the decorator, for code (and tests) that build handlers at run time."""
    sub = Subscriber(name=name, types=frozenset(types), handler=handler)
    subscriber_registry.register(sub)
    return sub


def unregister_subscriber(name: str) -> None:
    """Remove a subscriber (tests). A no-op for an unknown name."""
    subscriber_registry.unregister(name)


_loaded = False


def load_subscribers(*, force: bool = False) -> list[str]:
    """Import every ``subscribers`` module under ``pathcreators`` (once per process). Returns
    the module names imported. A broken module raises, like a broken router does."""
    global _loaded
    if _loaded and not force:
        return []
    import pathcreators

    imported = []
    for module in walk_modules(pathcreators):
        parts = module.split(".")
        if MODULE_NAME in parts[1:]:
            try:
                import_module(module)
            except Exception:
                log.exception("outbox.subscribers_import_failed", module=module)
                raise
            imported.append(module)
    _loaded = True
    return imported
