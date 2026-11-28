"""Builds the sign-in machinery once per process, in the router's lifespan."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import structlog
from fastapi import FastAPI

from pathcreators.db.session import Database
from pathcreators.integrations.email import EmailService, build_transport
from pathcreators.integrations.email.settings import EmailSettings
from pathcreators.security.auth.config import AuthConfig, resolve_auth_config
from pathcreators.security.auth.email_provider import EmailMagicLinkProvider
from pathcreators.security.auth.identity import IdentityProvider
from pathcreators.security.auth.ratelimit import (
    InMemoryRateLimiter,
    RateLimiter,
    RedisRateLimiter,
)
from pathcreators.security.auth.sessions import SessionManager
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import Settings, get_settings

log = structlog.get_logger(__name__)


@dataclass
class AuthRuntime:
    config: AuthConfig
    limiter: RateLimiter
    email: EmailService
    sessions: SessionManager
    provider: IdentityProvider | None
    """None when no database is configured: sign-in then answers 503. The router only
    knows the ``IdentityProvider`` interface, so another provider plugs in here."""


def build_auth_runtime(
    core: Settings,
    database: Database | None,
    *,
    auth: AuthSettings | None = None,
    email: EmailSettings | None = None,
) -> AuthRuntime:
    """Raises ``AuthConfigError`` / ``EmailConfigError`` (and the API refuses to start) on
    unsafe settings."""
    config = resolve_auth_config(core, auth or get_settings(AuthSettings))
    limiter: RateLimiter = (
        RedisRateLimiter.from_url(config.redis_url, fail_open=config.rate_limits_fail_open)
        if config.redis_url
        else InMemoryRateLimiter()
    )
    email_service = EmailService(
        build_transport(email or get_settings(EmailSettings), core.environment)
    )
    provider: IdentityProvider | None = (
        EmailMagicLinkProvider(config, database, email_service, limiter) if database else None
    )
    return AuthRuntime(config, limiter, email_service, SessionManager(config), provider)


@asynccontextmanager
async def auth_lifespan(app: FastAPI) -> AsyncIterator[None]:
    runtime = build_auth_runtime(app.state.settings, getattr(app.state, "database", None))
    app.state.auth = runtime
    log.info(
        "auth.ready",
        rate_limits="redis" if runtime.config.redis_url else "memory",
        cookie_secure=runtime.config.cookie_secure,
        dev_login=runtime.config.dev_login_enabled,
    )
    try:
        yield
    finally:
        await runtime.limiter.close()
        await runtime.email.close()
