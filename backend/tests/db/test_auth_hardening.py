"""Review follow-ups: real client IP, Redis outage, link preview, account switch, purge."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from pathcreators.security.auth.email_provider import EmailMagicLinkProvider
from pathcreators.security.auth.maintenance import purge_expired
from pathcreators.security.auth.ratelimit import RedisRateLimiter
from tests.db._auth_support import BASE_URL, AuthHarness, auth_harness

EMAIL = "bisharah@example.org"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        await harness.refresh_csrf()
        yield harness


# --- client IP behind a proxy -----------------------------------------------------------


async def _start_via(auth: AuthHarness, peer: str, forwarded_for: str | None) -> int:
    transport = ASGITransport(app=auth.asgi, client=(peer, 40000))
    async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
        headers = {"X-Forwarded-For": forwarded_for} if forwarded_for else {}
        session = await client.get("/api/auth/session", headers=headers)
        headers["X-CSRF-Token"] = session.json()["csrf_token"]
        r = await client.post("/api/auth/sign-in", json={"email": EMAIL}, headers=headers)
        return r.status_code


async def test_per_ip_limits_key_on_the_real_client_behind_a_trusted_proxy(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url,
        monkeypatch,
        PATHCREATORS_TRUSTED_PROXY_CIDRS="10.0.0.0/8",
        PATHCREATORS_AUTH_START_LIMIT_PER_IP="1",
    ) as auth:
        ingress = "10.244.0.5"
        # Two people behind the same ingress get their own limits...
        assert await _start_via(auth, ingress, "203.0.113.1") == 202
        assert await _start_via(auth, ingress, "203.0.113.2") == 202
        assert await _start_via(auth, ingress, "203.0.113.1") == 429
        # ...and a client that isn't a trusted proxy can't pick its own address.
        assert await _start_via(auth, "198.51.100.9", "203.0.113.50") == 202
        assert await _start_via(auth, "198.51.100.9", "203.0.113.51") == 429


async def test_without_trusted_proxies_forwarded_for_is_ignored(auth: AuthHarness) -> None:
    transport = ASGITransport(app=auth.asgi, client=("198.51.100.9", 40000))
    async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
        r = await client.get("/healthz", headers={"X-Forwarded-For": "203.0.113.1"})
        assert r.status_code == 200
    assert not any("ProxyHeaders" in str(m.cls) for m in auth.app.user_middleware)


# --- Redis outage -----------------------------------------------------------------------


async def test_sign_in_fails_closed_when_the_rate_limit_store_is_down(
    auth: AuthHarness,
) -> None:
    broken = RedisRateLimiter.from_url("redis://127.0.0.1:1/0", fail_open=False)
    try:
        auth.runtime.limiter = broken
        provider = auth.runtime.provider
        assert isinstance(provider, EmailMagicLinkProvider)
        provider._limiter = broken
        start = await auth.start(EMAIL)
        assert start.status_code == 503
        assert start.json()["detail"]["code"] == "try_again_shortly"
        code = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": "123456"})
        assert code.status_code == 503
        link = await auth.post("/api/auth/sign-in/link", {"token": "x" * 43})
        assert link.status_code == 503
        assert auth.outbox == []
    finally:
        await broken.close()


# --- login CSRF: preview and account switch ---------------------------------------------


async def test_the_link_says_who_it_signs_in_as_without_being_used(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    token = auth.token_for(EMAIL)
    preview = await auth.post("/api/auth/sign-in/link/preview", {"token": token})
    assert preview.status_code == 200
    assert preview.json() == {"email_hint": "b***@example.org"}
    assert (await auth.post("/api/auth/sign-in/link", {"token": token})).status_code == 200
    gone = await auth.post("/api/auth/sign-in/link/preview", {"token": token})
    assert gone.status_code == 400
    assert gone.json()["detail"]["code"] == "invalid_link"
    no_csrf = await auth.client.post("/api/auth/sign-in/link/preview", json={"token": token})
    assert no_csrf.status_code == 403


async def test_signing_in_as_someone_else_says_so(auth: AuthHarness) -> None:
    first = await auth.sign_in("maya.cohen@example.org")
    assert first.json()["switched_from"] is None
    again = await auth.sign_in("maya.cohen@example.org")
    assert again.json()["switched_from"] is None  # same person
    other = await auth.sign_in(EMAIL)
    assert other.json()["switched_from"] == "Maya Cohen"


# --- housekeeping -----------------------------------------------------------------------


async def test_purge_deletes_expired_sessions_and_old_emails(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await auth.sign_in(EMAIL)
    await auth.sign_in("maya@example.org")  # rotation leaves one live session
    await auth.start("old@example.org")
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE auth_sign_in_challenges SET expires_at = now() - interval '2 days' "
                "WHERE email = 'old@example.org'"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO auth_sessions (token_hash, user_id, issuer, last_seen_at, expires_at)"
                " SELECT decode(md5(random()::text), 'hex') || decode(md5('x'), 'hex'), id,"
                " 'test', now() - interval '8 days', now() + interval '1 day' FROM users LIMIT 1"
            )
        )
    async with AsyncSession(engine) as db:
        result = await purge_expired(
            db, idle_seconds=7 * 24 * 3600, now=datetime.now(UTC) + timedelta(seconds=1)
        )
    assert result.sessions == 1
    assert result.sign_in_emails == 1
    assert (await auth.client.get("/api/auth/me")).status_code == 200  # live one kept
