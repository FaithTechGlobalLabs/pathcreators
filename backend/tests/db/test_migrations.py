from __future__ import annotations

import asyncio

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from pathcreators.db.base import Base
from pathcreators.db.registry import import_all_models
from pathcreators.devtools.migrations import alembic_config, heads


def test_single_head() -> None:
    assert len(heads()) == 1


async def test_database_is_at_head(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        revision = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    assert revision == heads()[0]


async def test_models_match_migrations(engine: AsyncEngine) -> None:
    """Fails when a model changed without a migration (run `just backend::migration`)."""
    import_all_models()

    def diff(sync_conn: object) -> list[object]:
        context = MigrationContext.configure(sync_conn)  # type: ignore[arg-type]
        return list(compare_metadata(context, Base.metadata))

    async with engine.connect() as conn:
        assert await conn.run_sync(diff) == []


async def test_downgrade_and_upgrade_round_trip(scratch_database_url: str) -> None:
    # A database of its own: downgrades refuse to drop tables that hold rows (the audit log).
    database_url = scratch_database_url
    config = alembic_config()
    config.attributes["database_url"] = database_url
    # Alembic's env.py runs its own event loop, so call it from a worker thread.
    await asyncio.to_thread(command.upgrade, config, "head")
    await asyncio.to_thread(command.downgrade, config, "base")
    await asyncio.to_thread(command.upgrade, config, "head")
    engine = create_async_engine(database_url)
    async with engine.connect() as conn:
        revision = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    await engine.dispose()
    assert revision == heads()[0]
