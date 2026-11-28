"""Database settings, owned by the db module (see pathcreators.settings for the pattern)."""

from __future__ import annotations

from pydantic import SecretStr

from pathcreators.settings import ModuleSettings


class DatabaseSettings(ModuleSettings):
    database_url: SecretStr | None = None
    """Async SQLAlchemy URL (postgresql+asyncpg://…) the app connects with, as its own
    least-privilege role. Secret file: .secrets/database_url."""

    database_migrations_url: SecretStr | None = None
    """Async URL of the schema owner, used only by Alembic (migrations). Secret file:
    .secrets/database_migrations_url. Required in staging and production; locally and in
    tests Alembic falls back to ``database_url`` when it is unset."""

    database_pool_size: int = 5
    database_connect_timeout_seconds: float = 3.0
    database_echo: bool = False
