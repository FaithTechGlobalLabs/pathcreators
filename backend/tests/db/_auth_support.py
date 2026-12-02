"""Helpers for the sign-in tests: an app on the test database with an in-memory mailbox."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.integrations.email import EmailMessage, InMemoryTransport
from pathcreators.security.auth.runtime import AuthRuntime

BASE_URL = "http://127.0.0.1"
TABLES = "auth_sessions, auth_sign_in_challenges, role_grants, user_identities, users"


@dataclass
class AuthHarness:
    app: FastAPI
    client: AsyncClient
    asgi: Any = None
    csrf: str = ""

    @asynccontextmanager
    async def from_ip(self, ip: str) -> AsyncIterator[AuthHarness]:
        """Another browser on the same app, connecting from ``ip`` (own cookie jar)."""
        transport = ASGITransport(app=self.asgi, client=(ip, 50000))
        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            other = AuthHarness(app=self.app, client=client, asgi=self.asgi)
            await other.refresh_csrf()
            yield other

    @property
    def runtime(self) -> AuthRuntime:
        runtime: AuthRuntime = self.app.state.auth
        return runtime

    @property
    def outbox(self) -> list[EmailMessage]:
        transport = self.runtime.email.transport
        assert isinstance(transport, InMemoryTransport)
        return transport.outbox

    async def refresh_csrf(self) -> str:
        response = await self.client.get("/api/auth/session")
        assert response.status_code == 200
        self.csrf = str(response.json()["csrf_token"])
        return self.csrf

    async def post(self, url: str, json: dict[str, Any] | None = None, **kw: Any) -> Response:
        """POST with the current CSRF token, keeping the token the answer hands back."""
        headers = {"X-CSRF-Token": self.csrf, **kw.pop("headers", {})}
        response = await self.client.post(url, json=json, headers=headers, **kw)
        if response.status_code == 200 and "csrf_token" in response.text:
            self.csrf = str(response.json()["csrf_token"])
        return response

    def set_cookie(self, name: str, value: str) -> None:
        """Replace a cookie the way a browser (or an attacker) would."""
        self.client.cookies.delete(name)
        self.client.cookies.set(name, value, domain="127.0.0.1")

    async def start(self, email: str) -> Response:
        return await self.post("/api/auth/sign-in", {"email": email})

    def last_mail(self, email: str) -> EmailMessage:
        email = email.strip().lower()
        mails = [m for m in self.outbox if m.to == email]
        assert mails, f"no email to {email}"
        return mails[-1]

    def code_for(self, email: str) -> str:
        """The 6-digit code: in a sign-in email's subject, else in the body (deleting an
        account, whose subject says what the code is for)."""
        mail = self.last_mail(email)
        match = re.search(r"\b(\d{6})\b", mail.subject) or re.search(r"\b(\d{6})\b", mail.text)
        assert match
        return match.group(1)

    def token_for(self, email: str) -> str:
        match = re.search(r"/sign-in/link#token=([A-Za-z0-9_\-]+)", self.last_mail(email).text)
        assert match
        return match.group(1)

    async def sign_in(self, email: str) -> Response:
        await self.refresh_csrf()
        assert (await self.start(email)).status_code == 202
        response = await self.post(
            "/api/auth/sign-in/code", {"email": email, "code": self.code_for(email)}
        )
        assert response.status_code == 200, response.text
        return response


async def truncate(database_url: str) -> None:
    engine = create_async_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    await engine.dispose()


@asynccontextmanager
async def auth_harness(
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    *,
    app: FastAPI | None = None,
    **env: str,
) -> AsyncIterator[AuthHarness]:
    """An app with email in memory, rate limits in memory and the given extra env vars."""
    from pathcreators.settings import get_settings

    settings = {
        "PATHCREATORS_EMAIL_TRANSPORT": "memory",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": "http://127.0.0.1:5173",
        **env,
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    await truncate(database_url)
    app = app or create_app(
        database_settings=DatabaseSettings(database_url=SecretStr(database_url))
    )
    async with LifespanManager(app) as manager:
        transport = ASGITransport(app=manager.app)
        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            yield AuthHarness(app=app, client=client, asgi=manager.app)
