"""/api/health and /readyz against a real database (the web page's data source)."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from httpx2 import ASGITransport, AsyncClient
from pydantic import SecretStr

from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.devtools.migrations import heads


async def _client(url: str | None) -> AsyncIterator[AsyncClient]:
    settings = DatabaseSettings(database_url=SecretStr(url) if url else None)
    app = create_app(database_settings=settings)
    async with LifespanManager(app) as manager:
        transport = ASGITransport(app=manager.app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.fixture
async def client(migrated_database_url: str) -> AsyncIterator[AsyncClient]:
    async for c in _client(migrated_database_url):
        yield c


async def test_health_reads_through_the_database(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["database"]["status"] == "connected"
    assert body["database"]["schema_revision"] == heads()[0]
    assert (await client.get("/readyz")).status_code == 200


async def test_health_when_database_is_down() -> None:
    # Nothing listens on port 1; the probe must fail fast and say so without leaking the URL.
    # The throwaway password is generated so no credential-shaped literal sits in git.
    password = secrets.token_urlsafe(12)
    url = f"postgresql+asyncpg://nobody:{password}@127.0.0.1:1/nothing"
    async for client in _client(url):
        response = await client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body == {**body, "status": "degraded"}
        assert body["database"]["status"] == "unavailable"
        assert password not in response.text
        assert (await client.get("/readyz")).status_code == 503


async def test_health_when_database_is_not_configured() -> None:
    async for client in _client(None):
        body = (await client.get("/api/health")).json()
        assert body["database"]["status"] == "not_configured"
        assert body["status"] == "degraded"
