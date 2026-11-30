"""E14.S6 R-43: the console's routing panel reads running per-upstream totals, kept by the
metering writer, instead of grouping every usage record of the event on each 15 s poll.

The totals must say exactly what grouping the records says, and keep saying it when the
records are gone (the retention policy may delete them; per-event usage is kept).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from alembic import command
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators.db.session import Database
from pathcreators.devtools.migrations import alembic_config
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user
from pathcreators.gateway.metering.models import AIUsageRecord, AIUsageUpstreamTotal
from pathcreators.gateway.metering.views import usage_by_upstream
from pathcreators.gateway.metering.writer import BufferedUsageWriter
from pathcreators.gateway.proxy.usage import UsageRecord
from tests.db._auth_support import AuthHarness
from tests.db._events_support import insert_event
from tests.db.test_device_flow import approved_team, auth, clock
from tests.db.test_teams_api import People, people

__all__ = ["auth", "clock", "people"]

MIGRATION = "084cb9b140ee"


def _usage(event_id: str, team_id: str, upstream: str, model: str, n: int) -> UsageRecord:
    return UsageRecord(
        route="/v1/messages",
        started_at=datetime.now(UTC).timestamp(),
        team_id=uuid.UUID(team_id),
        event_id=uuid.UUID(event_id),
        status=200,
        outcome="ok" if upstream else "no_upstream",
        requested_model=model,
        served_model=model,
        upstream=upstream,
        input_tokens=100 + n,
        output_tokens=10 + n,
        cache_creation_input_tokens=n,
        cache_read_input_tokens=2 * n,
        cost_micros=600 + n,
    )


async def _grouped_records(db: AsyncSession, event_id: uuid.UUID) -> list[tuple[Any, ...]]:
    """What the panel showed before R-43: every record of the event, grouped."""
    r = AIUsageRecord
    rows = await db.execute(
        select(
            r.upstream,
            r.served_model,
            func.count(),
            func.sum(r.input_tokens),
            func.sum(r.output_tokens),
            func.sum(r.cache_read_input_tokens),
            func.sum(r.cache_creation_input_tokens),
            func.sum(r.cost_micros),
        )
        .where(r.event_id == event_id, r.upstream != "")
        .group_by(r.upstream, r.served_model)
    )
    return sorted(tuple(row) for row in rows)


def _panel(rows: list[Any]) -> list[tuple[Any, ...]]:
    return sorted(
        (
            u.upstream,
            u.served_model,
            u.requests,
            u.input_tokens,
            u.output_tokens,
            u.cache_read_tokens,
            u.cache_write_tokens,
            round(u.cost_usd * 1_000_000),
        )
        for u in rows
    )


async def test_the_routing_panel_reads_running_totals_not_the_records(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await approved_team(auth, people)
    database: Database = auth.app.state.database
    writer = BufferedUsageWriter(database.session, batch_size=4)
    usages = [
        _usage(event_id, team_id, upstream, model, n)
        for n, (upstream, model) in enumerate(
            [
                ("anthropic-1", "claude-opus-5-5"),
                ("anthropic-1", "claude-opus-5-5"),
                ("anthropic-1", "claude-sonnet-4-5"),
                ("bedrock-1", "claude-opus-5-5"),
                ("", "claude-opus-5-5"),  # no upstream served it: not on the panel
                ("bedrock-1", "claude-opus-5-5"),
            ]
        )
    ]
    for usage in usages:
        writer.add(usage)
    writer.add(usages[0])  # a retried record counts once
    await writer.flush()
    writer.add(usages[1])  # and once more, in a later batch
    await writer.flush()

    event = uuid.UUID(event_id)
    async with database.session() as db:
        grouped = await _grouped_records(db, event)
        panel = _panel(await usage_by_upstream(db, event))
        assert panel == grouped
        assert {(u, m, n) for u, m, n, *_ in panel} == {
            ("anthropic-1", "claude-opus-5-5", 2),
            ("anthropic-1", "claude-sonnet-4-5", 1),
            ("bedrock-1", "claude-opus-5-5", 2),
        }
        # One row per team, upstream and model: the poll's cost doesn't grow with requests.
        mine = AIUsageUpstreamTotal.event_id == event
        assert await db.scalar(select(func.count()).where(mine)) == 3

        # The panel no longer reads the records at all: with them gone it says the same.
        await db.execute(delete(AIUsageRecord).where(AIUsageRecord.event_id == event))
        await db.commit()
        assert _panel(await usage_by_upstream(db, event)) == grouped


async def test_the_migration_fills_the_totals_from_existing_records(
    scratch_database_url: str,
) -> None:
    """Records written before the upgrade are on the panel after it."""
    config = alembic_config()
    config.attributes["database_url"] = scratch_database_url
    await asyncio.to_thread(command.upgrade, config, "head")
    engine = create_async_engine(scratch_database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as db:
            event_id = await insert_event(db)
            lead = await get_or_create_user(
                db, VerifiedIdentity(EMAIL_ISSUER, "lead@example.org", "lead@example.org", True)
            )
            team_id = uuid.uuid4()
            await db.execute(
                text(
                    "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                    " VALUES (:t, :e, 'Lamplight', :l, 'approved')"
                ),
                {"t": team_id, "e": event_id, "l": lead.id},
            )
            await db.commit()
        writer = BufferedUsageWriter(sessions)
        for n, upstream in enumerate(["anthropic-1", "anthropic-1", "bedrock-1", ""]):
            writer.add(_usage(str(event_id), str(team_id), upstream, "claude-opus-5-5", n))
        await writer.flush()
        async with sessions() as db:
            before = _panel(await usage_by_upstream(db, event_id))
            assert len(before) == 2

        # Back to before the totals existed (the records stay), then up again.
        await asyncio.to_thread(command.downgrade, config, f"{MIGRATION}-1")
        async with engine.connect() as conn:
            revision = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar()
            assert revision != MIGRATION
            assert (await conn.execute(text("SELECT count(*) FROM ai_usage_records"))).scalar() == 4
        await asyncio.to_thread(command.upgrade, config, "head")
        async with sessions() as db:
            assert _panel(await usage_by_upstream(db, event_id)) == before
            assert before == await _grouped_records(db, event_id)
    finally:
        await engine.dispose()
