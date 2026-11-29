"""``outbox.deliver``: only a conflict on the delivery's own row counts as "already delivered".
An ``IntegrityError`` from the subscriber's own writes is a failure: retried, then failed
(found by E08.S1; before, it was recorded as dispatched and never retried)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.outbox import DomainEvent
from pathcreators.outbox.dispatcher import deliver, domain_event
from pathcreators.outbox.models import OutboxDelivery, OutboxEvent
from pathcreators.outbox.registry import Subscriber
from pathcreators.settings import get_settings

pytestmark = pytest.mark.db


@pytest.fixture
async def database(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Database]:
    engine = create_async_engine(migrated_database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE outbox_events CASCADE"))
    await engine.dispose()
    monkeypatch.setenv("PATHCREATORS_OUTBOX_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("PATHCREATORS_OUTBOX_RETRY_BASE_SECONDS", "60")
    get_settings.cache_clear()
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert database is not None
    yield database
    await database.dispose()
    get_settings.cache_clear()


async def _violate_a_foreign_key(db: AsyncSession, event: DomainEvent) -> None:
    # A team that doesn't exist: the subscriber's own write breaks a constraint.
    await db.execute(
        text("INSERT INTO team_projects (team_id, summary) VALUES (:t, 'x')"),
        {"t": uuid.uuid4()},
    )
    await db.flush()


async def _emit(database: Database, type_: str) -> uuid.UUID:
    async with database.session() as db:
        await outbox.emit(db, type_, payload={"n": 1})
        await db.commit()
        event_id = await db.scalar(select(OutboxEvent.id).where(OutboxEvent.type == type_))
    assert event_id is not None
    return event_id


async def test_a_subscribers_integrity_error_is_retried_then_failed(database: Database) -> None:
    outbox.register_subscriber("test-broken-fk", ["test.fk_broken"], _violate_a_foreign_key)
    try:
        event_id = await _emit(database, "test.fk_broken")
        first = await outbox.dispatch_due(database)
        assert (first.dispatched, first.retrying) == (0, 1)
        assert "IntegrityError" in first.errors[0]
        async with database.session() as db:
            await db.execute(
                text("UPDATE outbox_events SET next_attempt_at = now() - interval '1 second'")
            )
            await db.commit()
        second = await outbox.dispatch_due(database)
        assert (second.dispatched, second.failed) == (0, 1)
        async with database.session() as db:
            row = await db.get(OutboxEvent, event_id)
            delivered = await db.scalar(
                select(func.count())
                .select_from(OutboxDelivery)
                .where(OutboxDelivery.outbox_event_id == event_id)
            )
        assert row is not None
        assert row.dispatched_at is None
        assert row.failed_at is not None
        assert delivered == 0
    finally:
        outbox.unregister_subscriber("test-broken-fk")


async def test_an_already_recorded_delivery_is_a_duplicate_and_rolls_back(
    database: Database,
) -> None:
    writes: list[Any] = []

    async def write_and_note(db: AsyncSession, event: DomainEvent) -> None:
        await db.execute(text("CREATE TEMP TABLE IF NOT EXISTS t_dup (n int)"))
        writes.append(event.id)

    event_id = await _emit(database, "test.dup")
    async with database.session() as db:
        db.add(OutboxDelivery(outbox_event_id=event_id, subscriber="test-dup"))
        await db.commit()
        row = await db.get(OutboxEvent, event_id)
    assert row is not None
    sub = Subscriber(name="test-dup", types=frozenset({"test.dup"}), handler=write_and_note)
    assert await deliver(database, sub, domain_event(row), limit_seconds=5) is False
    assert writes == [event_id]
    async with database.session() as db:
        count = await db.scalar(
            select(func.count())
            .select_from(OutboxDelivery)
            .where(OutboxDelivery.outbox_event_id == event_id)
        )
    assert count == 1
