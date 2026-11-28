"""The events migration: it keeps role grants safe when it adds role_grants.event_id ->
events, and it refuses to downgrade over events or audit entries. Each test gets a database
of its own."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.devtools.migrations import alembic_config

BEFORE_EVENTS = "f0c186517b8c"


def _config(database_url: str) -> Config:
    config = alembic_config()
    config.attributes["database_url"] = database_url
    return config


async def _run(database_url: str, sql: str, **params: object) -> None:
    engine = create_async_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text(sql), params)
    await engine.dispose()


async def test_dangling_event_grants_are_recorded_then_removed(scratch_database_url: str) -> None:
    url = scratch_database_url
    await asyncio.to_thread(command.upgrade, _config(url), BEFORE_EVENTS)
    user_id, dangling_event = uuid.uuid4(), uuid.uuid4()
    await _run(
        url, "INSERT INTO users (id, email, display_name) VALUES (:id, 'x@e.org', 'X')", id=user_id
    )
    await _run(
        url,
        "INSERT INTO role_grants (user_id, role, event_id) VALUES"
        " (:u, 'event-manager', NULL), (:u, 'event-manager', :e)",
        u=user_id,
        e=dangling_event,
    )

    await asyncio.to_thread(command.upgrade, _config(url), "head")

    engine = create_async_engine(url)
    async with engine.connect() as conn:
        grants = await conn.execute(
            text("SELECT event_id FROM role_grants WHERE user_id = :u"), {"u": user_id}
        )
        assert [row.event_id for row in grants] == [None]  # the platform grant is kept
        rows = (
            await conn.execute(
                text(
                    "SELECT actor_type, actor_name, action, event_id, details"
                    " FROM audit_events WHERE target_id = :u"
                ),
                {"u": str(user_id)},
            )
        ).all()
    await engine.dispose()
    assert len(rows) == 1
    row = rows[0]
    assert (row.actor_type, row.actor_name, row.action) == ("system", "migration", "role.revoked")
    assert row.event_id == dangling_event
    assert row.details["reason"] == "event_does_not_exist"
    assert row.details["role"] == "event-manager"


@pytest.mark.parametrize(
    ("table", "sql"),
    [
        (
            "audit_events",
            "INSERT INTO audit_events (actor_type, actor_name, action, target_type)"
            " VALUES ('system', 'test', 'test.done', 'test')",
        ),
        (
            "events",
            "INSERT INTO events (name, timezone, starts_at, ends_at, build_starts_at,"
            " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
            " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES ('E', 'UTC',"
            " now(), now() + interval '6 hours', now(), now(), now() + interval '2 hours',"
            " 1, 1, 0, 0, 0, 1)",
        ),
    ],
)
async def test_downgrade_refuses_while_tables_hold_rows(
    scratch_database_url: str, table: str, sql: str
) -> None:
    url = scratch_database_url
    await asyncio.to_thread(command.upgrade, _config(url), "head")
    await _run(url, sql)
    with pytest.raises(RuntimeError, match=f"Refusing to downgrade: {table} holds 1"):
        await asyncio.to_thread(command.downgrade, _config(url), BEFORE_EVENTS)
    # Nothing was dropped.
    await _run(url, f"SELECT count(*) FROM {table}")  # noqa: S608 - fixed table names
