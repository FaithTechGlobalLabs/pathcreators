"""The outbox subscriber registry and payload rules (no database)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.outbox import registry as reg
from pathcreators.outbox.dispatcher import retry_delay
from pathcreators.outbox.registry import (
    DomainEvent,
    DuplicateSubscriberError,
    Subscriber,
    SubscriberRegistry,
)
from pathcreators.outbox.service import _json


async def handler(db: AsyncSession, event: DomainEvent) -> None:
    return None


async def other(db: AsyncSession, event: DomainEvent) -> None:
    return None


def test_subscribers_are_found_by_type_in_name_order() -> None:
    registry = SubscriberRegistry()
    registry.register(Subscriber("zeta", frozenset({"team.approved"}), handler))
    registry.register(Subscriber("alpha", frozenset({"team.approved", "team.rejected"}), other))
    assert [s.name for s in registry.for_type("team.approved")] == ["alpha", "zeta"]
    assert [s.name for s in registry.for_type("team.rejected")] == ["alpha"]
    assert registry.for_type("team.withdrawn") == []


def test_names_are_unique_and_well_formed() -> None:
    registry = SubscriberRegistry()
    registry.register(Subscriber("quota", frozenset({"team.approved"}), handler))
    # The same module imported twice is fine...
    registry.register(Subscriber("quota", frozenset({"team.approved"}), handler))
    # ...a different subscriber with the same name is not.
    with pytest.raises(DuplicateSubscriberError):
        registry.register(Subscriber("quota", frozenset({"team.approved"}), other))
    for bad in ("Quota", "", "has space", "x" * 65):
        with pytest.raises(ValueError, match="subscriber name"):
            registry.register(Subscriber(bad, frozenset({"team.approved"}), handler))
    with pytest.raises(ValueError, match="no event types"):
        registry.register(Subscriber("empty", frozenset(), handler))
    with pytest.raises(ValueError, match="dotted lower case"):
        registry.register(Subscriber("typo", frozenset({"TeamApproved"}), handler))


def test_load_subscribers_imports_every_subscribers_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    imported: list[str] = []
    monkeypatch.setattr(
        reg,
        "walk_modules",
        lambda package: [
            "pathcreators.gateway.quota.models",
            "pathcreators.gateway.quota.subscribers",
            "pathcreators.orchestrator.subscribers",
            "pathcreators.orchestrator.subscribers.namespace",
            "pathcreators.subscribers_helper",
        ],
    )
    monkeypatch.setattr(reg, "import_module", imported.append)
    monkeypatch.setattr(reg, "_loaded", False)
    expected = [
        "pathcreators.gateway.quota.subscribers",
        "pathcreators.orchestrator.subscribers",
        "pathcreators.orchestrator.subscribers.namespace",
    ]
    assert reg.load_subscribers() == expected
    assert imported == expected
    assert reg.load_subscribers() == [], "once per process"
    assert reg.load_subscribers(force=True) == expected


def test_the_real_tree_loads() -> None:
    reg.load_subscribers(force=True)  # every subscribers module under pathcreators imports


def test_payloads_are_json() -> None:
    when = datetime(2030, 3, 10, 18, tzinfo=UTC)
    value: Any = _json({"id": uuid.UUID(int=5), "at": when, "ids": (uuid.UUID(int=1),)})
    assert value == {
        "id": "00000000-0000-0000-0000-000000000005",
        "at": "2030-03-10T18:00:00+00:00",
        "ids": ["00000000-0000-0000-0000-000000000001"],
    }
    with pytest.raises(TypeError, match="JSON-like"):
        _json({"x": object()})


def test_retries_back_off_up_to_an_hour() -> None:
    assert retry_delay(1, 5) == timedelta(seconds=5)
    assert retry_delay(2, 5) == timedelta(seconds=10)
    assert retry_delay(4, 5) == timedelta(seconds=40)
    assert retry_delay(30, 5) == timedelta(hours=1)
