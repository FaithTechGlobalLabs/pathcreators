"""The app's least-privilege database role (created and granted by the events migration):
it can run the app, but it can't rewrite the audit log, even by switching triggers off."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from tests.db._events_support import insert_event


@pytest.fixture
async def app_conn(app_database_url: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(app_database_url)
    async with engine.connect() as conn:
        yield conn
    await engine.dispose()


async def _refused(conn: AsyncConnection, sql: str, message: str) -> None:
    with pytest.raises(DBAPIError, match=message):
        async with conn.begin():
            await conn.execute(text(sql))


async def test_the_app_role_appends_to_and_reads_the_audit_log(app_conn: AsyncConnection) -> None:
    marker = uuid.uuid4().hex
    async with app_conn.begin():
        await app_conn.execute(
            text(
                "INSERT INTO audit_events (actor_type, actor_name, action, target_type, target_id)"
                " VALUES ('system', 'test', 'test.done', 'test', :m)"
            ),
            {"m": marker},
        )
    async with app_conn.begin():
        found = await app_conn.execute(
            text("SELECT count(*) FROM audit_events WHERE target_id = :m"), {"m": marker}
        )
        assert found.scalar() == 1


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("UPDATE audit_events SET action = 'test.changed'", "permission denied"),
        ("DELETE FROM audit_events", "permission denied"),
        ("TRUNCATE audit_events", "permission denied"),
        ("ALTER TABLE audit_events DISABLE TRIGGER ALL", "must be owner"),
        ("ALTER TABLE audit_events DISABLE TRIGGER audit_events_append_only", "must be owner"),
        ("UPDATE alembic_version SET version_num = 'x'", "permission denied"),
        ("TRUNCATE events", "permission denied"),
        ("DROP TABLE events", "must be owner"),
        ("CREATE TABLE app_made_this (id int)", "permission denied"),
    ],
)
async def test_the_app_role_cannot(app_conn: AsyncConnection, sql: str, message: str) -> None:
    await _refused(app_conn, sql, message)


async def test_the_app_role_reads_and_writes_app_tables(app_conn: AsyncConnection) -> None:
    async with app_conn.begin() as tx:
        event_id = await insert_event(app_conn)
        await app_conn.execute(
            text("UPDATE events SET max_teams = 12 WHERE id = :id"), {"id": event_id}
        )
        await app_conn.execute(text("DELETE FROM events WHERE id = :id"), {"id": event_id})
        version = await app_conn.execute(text("SELECT version_num FROM alembic_version"))
        assert version.scalar()
        await tx.rollback()


async def test_tables_from_later_migrations_are_granted_too(
    migrated_database_url: str, app_conn: AsyncConnection
) -> None:
    owner = create_async_engine(migrated_database_url)
    table = f"later_{uuid.uuid4().hex[:8]}"
    async with owner.begin() as conn:
        await conn.execute(text(f"CREATE TABLE {table} (id int)"))
    try:
        async with app_conn.begin():
            await app_conn.execute(text(f"INSERT INTO {table} VALUES (1)"))  # noqa: S608
    finally:
        async with owner.begin() as conn:
            await conn.execute(text(f"DROP TABLE {table}"))
        await owner.dispose()
