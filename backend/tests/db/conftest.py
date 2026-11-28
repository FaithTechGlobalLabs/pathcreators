"""Real-Postgres fixtures for ``@pytest.mark.db`` tests.

By default a throwaway ``postgres:16-alpine`` container is started with testcontainers:
named ``pc-test-pg-*``, published on 127.0.0.1 only, Ryuk disabled (the reaper would publish
a port on all interfaces), and removed at the end of the session.

Set ``PATHCREATORS_TEST_DATABASE_URL`` to an admin URL of an existing server instead (for
example the local compose Postgres); a uniquely named database is created and dropped.
"""

from __future__ import annotations

import os
import secrets
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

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


@dataclass(frozen=True)
class AppRole:
    """The least-privilege role the app connects as (created by the events migration)."""

    name: str
    password: str


@pytest.fixture(scope="session")
def app_role() -> AppRole:
    return AppRole(f"pc_test_app_{uuid.uuid4().hex[:8]}", secrets.token_urlsafe(24))


@pytest.fixture(scope="session")
def migrated_database_url(database_url: str, app_role: AppRole) -> Iterator[str]:
    """The session database upgraded to the Alembic head, as the owner, with the app role
    created and granted (as ``database_migrations_url`` + ``database_url`` would)."""
    config = alembic_config()
    config.attributes["database_url"] = database_url
    config.attributes["app_role_credentials"] = (app_role.name, app_role.password)
    command.upgrade(config, "head")
    yield database_url
    _drop_role(database_url, app_role.name)


def _drop_role(database_url: str, role: str) -> None:
    import asyncio

    async def run() -> None:
        engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT")
        async with engine.connect() as conn:
            quoted = (
                await conn.execute(text("SELECT quote_ident(CAST(:r AS text))"), {"r": role})
            ).scalar()
            await conn.execute(text(f"DROP OWNED BY {quoted}"))
            await conn.execute(text(f"DROP ROLE IF EXISTS {quoted}"))
        await engine.dispose()

    asyncio.run(run())


@pytest.fixture(scope="session")
def app_database_url(migrated_database_url: str, app_role: AppRole) -> str:
    """The session database, connecting as the app's least-privilege role."""
    url = make_url(migrated_database_url).set(username=app_role.name, password=app_role.password)
    return url.render_as_string(hide_password=False)


@pytest.fixture
async def scratch_database_url(database_url: str) -> AsyncIterator[str]:
    """An empty database of its own on the same server (for migration up/down tests)."""
    name = f"pc_scratch_{uuid.uuid4().hex[:8]}"
    admin = create_async_engine(database_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield make_url(database_url).set(database=name).render_as_string(hide_password=False)
    finally:
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await admin.dispose()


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
