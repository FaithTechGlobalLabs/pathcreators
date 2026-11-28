"""Real-Postgres fixtures for ``@pytest.mark.db`` tests.

By default a throwaway ``postgres:16-alpine`` container is started with testcontainers:
named ``pc-test-pg-*``, published on 127.0.0.1 only, Ryuk disabled (the reaper would publish
a port on all interfaces), and removed at the end of the session.

Set ``PATHCREATORS_TEST_DATABASE_URL`` to an admin URL of an existing server instead (for
example the local compose Postgres); a uniquely named database is created and dropped.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from pathcreators.devtools.migrations import alembic_config

POSTGRES_IMAGE = "postgres:16-alpine"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/tests/db/" in str(item.path):
            item.add_marker(pytest.mark.db)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Async URL of an empty database that lives for the whole test session."""
    external = os.environ.get("PATHCREATORS_TEST_DATABASE_URL")
    if external:
        yield from _external_database(external)
    else:
        yield from _container_database()


def _container_database() -> Iterator[str]:
    os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
    from testcontainers.community.postgres import PostgresContainer

    container = PostgresContainer(POSTGRES_IMAGE, driver="asyncpg")
    container.with_name(f"pc-test-pg-{uuid.uuid4().hex[:8]}")
    container.with_kwargs(labels={"com.pathcreators.purpose": "pytest"})
    # Publish on loopback only (docker-py accepts a (host_ip, host_port) tuple).
    container.ports["5432"] = ("127.0.0.1", None)  # type: ignore[assignment]
    with container:
        yield container.get_connection_url(host="127.0.0.1")


def _external_database(admin_url: str) -> Iterator[str]:
    import asyncio

    url = make_url(admin_url)
    name = f"pc_test_{uuid.uuid4().hex[:8]}"

    async def run(sql: str) -> None:
        engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
        async with engine.connect() as conn:
            await conn.execute(text(sql))
        await engine.dispose()

    asyncio.run(run(f'CREATE DATABASE "{name}"'))
    try:
        yield url.set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(run(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture(scope="session")
def migrated_database_url(database_url: str) -> str:
    """The session database upgraded to the Alembic head."""
    config = alembic_config()
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    return database_url


@pytest.fixture(scope="session")
async def engine(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def connection(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """A connection inside a transaction that is rolled back after the test."""
    async with engine.connect() as conn:
        transaction = await conn.begin()
        try:
            yield conn
        finally:
            await transaction.rollback()
