"""Alembic environment (async). The URL comes from settings, never from alembic.ini."""

from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import async_engine_from_config

from pathcreators.db.base import Base
from pathcreators.db.registry import import_all_models
from pathcreators.db.settings import DatabaseSettings
from pathcreators.settings import Environment, Settings

config = context.config
import_all_models()
target_metadata = Base.metadata


def _database_url() -> str:
    """Migrations run as the schema owner (``database_migrations_url``). Tests and tools may
    pass a URL explicitly. Only locally and in tests may Alembic fall back to ``database_url``."""
    explicit = config.attributes.get("database_url")
    if explicit:
        return str(explicit)
    settings = DatabaseSettings()
    if settings.database_migrations_url is not None:
        return settings.database_migrations_url.get_secret_value()
    local = Settings().environment in (Environment.LOCAL, Environment.TEST)
    if local and settings.database_url is not None:
        return settings.database_url.get_secret_value()
    raise SystemExit(
        "database_migrations_url is not set. Run `just init-secrets` (local) or provide "
        ".secrets/database_migrations_url / PATHCREATORS_DATABASE_MIGRATIONS_URL (the schema "
        "owner's URL; the app's database_url is not enough outside local and test)."
    )


def _app_role_credentials() -> tuple[str | None, str | None]:
    """The app's database role (and password, to create it if missing): the user in
    ``database_url``. Tests pass ``app_role_credentials``; an explicit URL without them means
    a one-user database, so there is no separate role to grant."""
    if "app_role_credentials" in config.attributes:
        role, password = config.attributes["app_role_credentials"]
        return role, password
    if config.attributes.get("database_url"):
        return None, None
    url = DatabaseSettings().database_url
    if url is None:
        return None, None
    parsed = make_url(url.get_secret_value())
    return parsed.username, parsed.password


config.attributes["app_role_credentials"] = _app_role_credentials()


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
