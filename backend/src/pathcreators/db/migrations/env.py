"""Alembic environment (async). The URL comes from settings, never from alembic.ini."""

from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from pathcreators.db.base import Base
from pathcreators.db.registry import import_all_models
from pathcreators.db.settings import DatabaseSettings

config = context.config
import_all_models()
target_metadata = Base.metadata


def _database_url() -> str:
    # Tests (and tools) may pass a URL explicitly; otherwise read settings.
    explicit = config.attributes.get("database_url")
    if explicit:
        return str(explicit)
    url = DatabaseSettings().database_url
    if url is None:
        raise SystemExit(
            "database_url is not set. Run `just init-secrets` (local) or provide "
            ".secrets/database_url / PATHCREATORS_DATABASE_URL."
        )
    return url.get_secret_value()


def _configure(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection: Connection) -> None:
    _configure(connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:  # an existing sync connection (used by tests)
        _run_sync(connection)
        return
    engine = async_engine_from_config(
        {"sqlalchemy.url": _database_url()}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    async with engine.connect() as conn:
        await conn.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
