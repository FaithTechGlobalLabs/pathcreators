"""The gateway on a real database: upstream records, event windows, and an upstream key that
comes from the encrypted store all the way to the upstream (E06.S2.T1 + T3, GW-04, GW-12)."""

from __future__ import annotations

import base64
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.upstreams import (
    DbUpstreamSource,
    UnsupportedUpstreamTypeError,
    register_upstream,
    set_upstream_enabled,
)
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.gateway.window.source import DbEventWindows
from pathcreators.security.credentials import CredentialSettings, CredentialStore
from pathcreators.settings import get_settings
from tests.db._events_support import event_times, insert_event
from tests.gateway.conftest import MemoryUsageSink, events, msg_body
from tests.gateway.fakes import anthropic_upstream
from tests.gateway.quota_support import quotas_for

ACTOR = audit.Actor.system("test")


@pytest.fixture
async def sessions(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database_url)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as db:
        await db.execute(text("DELETE FROM upstreams"))
        await db.execute(text("DELETE FROM org_credentials"))
        await db.commit()
    yield maker
    await engine.dispose()


@pytest.fixture
def keyring_file(isolated_settings: Path) -> Path:
    path = isolated_settings / "credentials_master_key"
    path.write_text(base64.b64encode(os.urandom(32)).decode())
    get_settings.cache_clear()
    return path


async def test_the_database_refuses_a_subscription_upstream(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as db:
        with pytest.raises(IntegrityError, match="ck_upstreams_type"):
            await db.execute(
                text(
                    "INSERT INTO upstreams (name, type, base_url) "
                    "VALUES ('seat-1', 'subscription', 'https://claude.ai')"
                )
            )
        await db.rollback()
        with pytest.raises(UnsupportedUpstreamTypeError, match="ADR-010"):
            await register_upstream(
                db,
                name="seat-1",
                type="subscription",
                base_url="https://claude.ai",
                credential_id=None,
                actor=ACTOR,
            )


async def test_upstreams_load_from_the_table_and_credentials_in_use_stay(
    sessions: async_sessionmaker[AsyncSession], keyring_file: Path
) -> None:
    store = CredentialStore(get_settings(CredentialSettings).keyring())
    tag = secrets.token_hex(3)  # unique names: other tests share this database
    anthropic, vertex = f"anthropic-{tag}", f"vertex-{tag}"
    async with sessions() as db:
        credential = await store.create(
            db,
            name=f"anthropic-key-{tag}",
            kind="anthropic_api_key",
            value=SecretStr("sk-test-" + secrets.token_hex(16)),
            actor=ACTOR,
        )
        await register_upstream(
            db,
            name=anthropic,
            type="anthropic_api",
            base_url="https://api.anthropic.test",
            credential_id=credential.id,
            models=["claude-*"],
            actor=ACTOR,
        )
        await register_upstream(
            db,
            name=vertex,
            type="cloud_claude",
            base_url="https://vertex.test",
            credential_id=None,
            tier=2,
            settings={"provider": "vertex", "region": "us-east5", "project": "pc-test"},
            actor=ACTOR,
        )
        await db.commit()
        assert await set_upstream_enabled(db, vertex, False, actor=ACTOR) is not None
        await db.commit()

    specs = [s for s in await DbUpstreamSource(sessions).load() if s.name in (anthropic, vertex)]
    assert [(s.name, s.type.value, s.tier, s.enabled) for s in specs] == [
        (anthropic, "anthropic_api", 1, True),
        (vertex, "cloud_claude", 2, False),
    ]
    assert specs[0].credential_id == credential.id
    assert specs[0].models == ("claude-*",)

    async with sessions() as db:
        with pytest.raises(IntegrityError, match="fk_upstreams_credential_id"):
            await db.execute(
                text("DELETE FROM org_credentials WHERE id = :c"), {"c": credential.id}
            )
        await db.rollback()


async def test_event_windows_come_from_the_events_table(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as db:
        event_id = await insert_event(db)
        await db.commit()
    windows = DbEventWindows(sessions)
    window = await windows.window(event_id)
    assert window is not None
    expected = event_times()
    assert abs((window.opens_at - expected["window_opens_at"]).total_seconds()) < 5
    assert window.closes_at > window.opens_at
    assert await windows.window(uuid.uuid4()) is None


async def test_upstream_key_goes_from_the_encrypted_store_to_the_upstream(
    sessions: async_sessionmaker[AsyncSession],
    keyring_file: Path,
    app_database_url: str,
) -> None:
    """The demo path minus Claude Code: an admin stored the key; the device sends only its
    builder token; the upstream receives the stored key. The gateway connects as the app's
    least-privilege database role."""
    pool_key = "sk-ant-api03-" + secrets.token_urlsafe(24)
    store = CredentialStore(get_settings(CredentialSettings).keyring())
    tag = secrets.token_hex(3)
    name = f"anthropic-{tag}"
    async with sessions() as db:
        # Only this test's upstream serves (the table is shared with other tests).
        await db.execute(text("UPDATE upstreams SET enabled = false"))
        credential = await store.create(
            db,
            name=f"anthropic-key-{tag}",
            kind="anthropic_api_key",
            value=SecretStr(pool_key),
            actor=ACTOR,
        )
        await register_upstream(
            db,
            name=name,
            type="anthropic_api",
            base_url="http://anthropic.test",
            credential_id=credential.id,
            actor=ACTOR,
        )
        await db.commit()

    fake = anthropic_upstream.create_app(name, pool_key)
    token = "pcb_" + secrets.token_urlsafe(16)
    stub = StubAccess.with_one_builder(token)
    usage = MemoryUsageSink()
    app = create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        policies=StaticPolicySource(RoutingPolicy()),
        usage=usage,
        quotas=quotas_for(stub),  # the stub's team isn't in the database (E06.S3)
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        http_client=lambda: httpx.AsyncClient(
            mounts={"http://anthropic.test": httpx.ASGITransport(app=fake)}
        ),
    )
    async with LifespanManager(app) as manager:
        database: Database = app.state.database
        assert database is not None
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
            r = await client.post(
                "/v1/messages",
                json=msg_body("MOCK:WRITE path=/work/a.txt content=hi"),
                headers={"authorization": f"Bearer {token}", "x-api-key": token},
            )
    assert r.status_code == 200, r.text
    assert events(r.content)[-1][0] == "message_stop"
    seen = fake.state.fake.last
    assert seen["x_api_key_sha256"] == anthropic_upstream.fingerprint(pool_key)
    assert seen["authorization_present"] is False
    assert pool_key not in r.text
    assert usage.records[-1].upstream == name
