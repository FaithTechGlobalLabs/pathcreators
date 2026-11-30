"""E14.S6 R-44: the platform database's connection budget and per-session limits."""

from __future__ import annotations

from pydantic import SecretStr

from pathcreators.db.session import Database, connect_args
from pathcreators.db.settings import DatabaseSettings
from pathcreators.jobs.settings import JobsSettings

URL = SecretStr("postgresql+asyncpg://app:pw@127.0.0.1:1/pathcreators")


def test_the_defaults_are_the_charts_budget() -> None:
    """scripts/tests/test_chart_db_budget.py counts with these numbers."""
    settings = DatabaseSettings()
    assert (settings.database_pool_size, settings.database_max_overflow) == (5, 3)
    assert JobsSettings().jobs_pool_size == 10


async def test_the_engine_never_opens_more_than_pool_plus_overflow() -> None:
    database = Database.from_settings(
        DatabaseSettings(database_url=URL, database_pool_size=3, database_max_overflow=2)
    )
    assert database is not None
    pool = database.engine.pool
    assert (pool.size(), pool._max_overflow) == (3, 2)  # type: ignore[attr-defined]
    await database.dispose()


def test_serving_processes_get_short_statement_and_transaction_limits() -> None:
    settings = DatabaseSettings()
    serving = connect_args(settings, serving=True)
    assert serving["timeout"] == settings.database_connect_timeout_seconds
    assert serving["server_settings"] == {
        "statement_timeout": "10000",
        "idle_in_transaction_session_timeout": "60000",
    }


def test_jobs_get_long_statements_and_no_idle_transaction_limit() -> None:
    jobs = connect_args(DatabaseSettings(), serving=False)
    assert jobs["server_settings"] == {
        "statement_timeout": "900000",
        "idle_in_transaction_session_timeout": "0",
    }
    # Below the job framework's own time limit, so a stuck statement ends first.
    assert JobsSettings().jobs_timeout_seconds > 900


def test_limits_are_configuration() -> None:
    settings = DatabaseSettings(
        database_statement_timeout_seconds=2.5, database_idle_in_transaction_timeout_seconds=0
    )
    assert connect_args(settings, serving=True)["server_settings"] == {
        "statement_timeout": "2500",
        "idle_in_transaction_session_timeout": "0",
    }
