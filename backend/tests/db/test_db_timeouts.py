"""E14.S6 R-44 on Postgres: every pooled connection of the API and the gateways carries a
``statement_timeout`` and an ``idle_in_transaction_session_timeout``; the worker's are longer.
"""

from __future__ import annotations

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import auth, clock

__all__ = ["auth", "clock"]


async def _limits(database: Database) -> tuple[str, str]:
    async with database.engine.connect() as conn:
        statement = (await conn.execute(text("SHOW statement_timeout"))).scalar_one()
        idle = (await conn.execute(text("SHOW idle_in_transaction_session_timeout"))).scalar_one()
    return statement, idle


async def test_the_api_connects_with_the_serving_limits(auth: AuthHarness) -> None:
    database: Database = auth.app.state.database
    assert await _limits(database) == ("10s", "1min")


async def test_the_worker_and_commands_connect_with_the_job_limits(app_database_url: str) -> None:
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert database is not None
    try:
        assert await _limits(database) == ("15min", "0")
    finally:
        await database.dispose()


async def test_a_slow_statement_is_cancelled_and_its_connection_reused(
    app_database_url: str,
) -> None:
    settings = DatabaseSettings(
        database_url=SecretStr(app_database_url),
        database_pool_size=1,
        database_max_overflow=0,
        database_statement_timeout_seconds=0.2,
    )
    database = Database.from_settings(settings, serving=True)
    assert database is not None
    try:
        async with database.session() as db:
            with pytest.raises(DBAPIError, match="statement timeout"):
                await db.execute(text("SELECT pg_sleep(2)"))
        async with database.session() as db:  # the one pooled connection still works
            assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
    finally:
        await database.dispose()
