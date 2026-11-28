"""Database settings, owned by the db module (see pathcreators.settings for the pattern)."""

from __future__ import annotations

from pydantic import SecretStr

from pathcreators.settings import ModuleSettings


class DatabaseSettings(ModuleSettings):
    database_url: SecretStr | None = None
    """Async SQLAlchemy URL (postgresql+asyncpg://…). Secret file: .secrets/database_url."""

    database_pool_size: int = 5
    database_connect_timeout_seconds: float = 3.0
    database_echo: bool = False
