"""Engine, sessions and the health probe for the platform database."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum

import structlog
from fastapi import HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from pathcreators.db.settings import DatabaseSettings

log = structlog.get_logger(__name__)


class DatabaseState(StrEnum):
    CONNECTED = "connected"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"


@dataclass(frozen=True)
class DatabaseStatus:
    state: DatabaseState
    schema_revision: str | None = None
    latency_ms: float | None = None


class Database:
    """Owns the async engine for one process. Created in the app lifespan."""

    def __init__(self, engine: AsyncEngine, *, probe_timeout_seconds: float = 3.0) -> None:
        self.engine = engine
        self.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
        self._probe_timeout = probe_timeout_seconds

    @classmethod
    def from_settings(cls, settings: DatabaseSettings) -> Database | None:
        if settings.database_url is None:
            return None
        engine = create_async_engine(
            settings.database_url.get_secret_value(),
            pool_size=settings.database_pool_size,
            pool_pre_ping=True,
            echo=settings.database_echo,
            hide_parameters=True,
            connect_args={"timeout": settings.database_connect_timeout_seconds},
        )
        return cls(engine, probe_timeout_seconds=settings.database_connect_timeout_seconds)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session

    async def probe(self) -> DatabaseStatus:
        """Read from the database: round-trip time and the applied Alembic revision."""
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self._probe_timeout), self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                try:
                    revision = (
                        await conn.execute(text("SELECT version_num FROM alembic_version"))
                    ).scalar_one_or_none()
                except ProgrammingError:  # migrations not applied yet
                    await conn.rollback()
                    revision = None
        except (OSError, DBAPIError, TimeoutError) as exc:
            # Log the error type only: driver messages can include connection details.
            log.warning("db.probe_failed", error=type(exc).__name__)
            return DatabaseStatus(DatabaseState.UNAVAILABLE)
        latency = round((time.perf_counter() - started) * 1000, 1)
        return DatabaseStatus(DatabaseState.CONNECTED, revision, latency)

    async def dispose(self) -> None:
        await self.engine.dispose()


def get_database(request: Request) -> Database:
    """FastAPI dependency: the process-wide ``Database`` (503 if not configured)."""
    database: Database | None = getattr(request.app.state, "database", None)
    if database is None:
        raise HTTPException(status_code=503, detail="Database is not configured")
    return database


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one ``AsyncSession`` per request."""
    async with get_database(request).session() as session:
        yield session
