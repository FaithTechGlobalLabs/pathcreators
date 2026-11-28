"""Auth settings are refused when unsafe for the environment (ADR-006: dev login, cookies)."""

from __future__ import annotations

import secrets
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr

from pathcreators.app import create_app
from pathcreators.security.auth.config import AuthConfigError, resolve_auth_config
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import Environment, Settings, get_settings

HTTPS = "https://pathcreators.example.org"


def _secret() -> SecretStr:
    return SecretStr(secrets.token_urlsafe(32))


def _production_ready(**overrides: Any) -> AuthSettings:
    values: dict[str, Any] = {
        "magic_link_secret": _secret(),
        "session_secret": _secret(),
        "auth_public_base_url": HTTPS,
        **overrides,
    }
    return AuthSettings(**values)


def _core(environment: Environment, *, redis: bool = True) -> Settings:
    url = SecretStr("redis://127.0.0.1:6379/0") if redis else None
    return Settings(environment=environment, redis_url=url)


@pytest.mark.parametrize("environment", [Environment.STAGING, Environment.PRODUCTION])
def test_a_complete_production_config_is_accepted(environment: Environment) -> None:
    config = resolve_auth_config(_core(environment), _production_ready())
    assert config.cookie_secure is True
    assert config.session_cookie == "__Host-pc_session"
    assert config.csrf_cookie == "__Host-pc_csrf"
    assert config.dev_login_enabled is False


@pytest.mark.parametrize(
    "environment", [Environment.STAGING, Environment.PRODUCTION, Environment.TEST]
)
def test_dev_login_cannot_be_enabled_outside_local(environment: Environment) -> None:
    with pytest.raises(AuthConfigError, match="auth_dev_login_enabled"):
        resolve_auth_config(_core(environment), _production_ready(auth_dev_login_enabled=True))


def test_dev_login_needs_a_loopback_url_even_locally() -> None:
    """Settings default to `local`; a deployment that forgot to set the environment still
    has a real public URL, so dev login stays off."""
    with pytest.raises(AuthConfigError, match="auth_dev_login_enabled"):
        resolve_auth_config(
            _core(Environment.LOCAL, redis=False),
            AuthSettings(auth_dev_login_enabled=True, auth_public_base_url=HTTPS),
        )
    ok = resolve_auth_config(
        _core(Environment.LOCAL, redis=False),
        AuthSettings(auth_dev_login_enabled=True, auth_public_base_url="http://127.0.0.1:58173"),
    )
    assert ok.dev_login_enabled is True


def test_production_refuses_to_start_with_dev_login(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "PATHCREATORS_ENVIRONMENT": "production",
        "PATHCREATORS_AUTH_DEV_LOGIN_ENABLED": "true",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": HTTPS,
        "PATHCREATORS_MAGIC_LINK_SECRET": secrets.token_urlsafe(32),
        "PATHCREATORS_SESSION_SECRET": secrets.token_urlsafe(32),
        "PATHCREATORS_REDIS_URL": "redis://127.0.0.1:6379/0",
        "PATHCREATORS_TRUSTED_PROXY_CIDRS": "10.0.0.0/8",
        "PATHCREATORS_SMTP_HOST": "smtp.example.org",
        "PATHCREATORS_EMAIL_FROM_ADDRESS": "no-reply@pathcreators.example.org",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    app = create_app()

    async def start() -> None:
        async with LifespanManager(app):
            pass

    import asyncio

    with pytest.raises(AuthConfigError, match="auth_dev_login_enabled"):
        asyncio.run(start())


def test_cookies_drop_secure_only_for_loopback_http_in_development() -> None:
    local = resolve_auth_config(
        _core(Environment.LOCAL, redis=False),
        AuthSettings(auth_public_base_url="http://127.0.0.1:58173"),
    )
    assert local.cookie_secure is False
    assert local.session_cookie == "pc_session"

    lan = resolve_auth_config(
        _core(Environment.LOCAL), AuthSettings(auth_public_base_url="https://dev.example.org")
    )
    assert lan.cookie_secure is True

    with pytest.raises(AuthConfigError, match="auth_cookie_secure"):
        resolve_auth_config(
            _core(Environment.LOCAL),
            AuthSettings(auth_public_base_url="https://dev.example.org", auth_cookie_secure=False),
        )
    with pytest.raises(AuthConfigError):
        resolve_auth_config(
            _core(Environment.PRODUCTION), _production_ready(auth_cookie_secure=False)
        )


@pytest.mark.parametrize("missing", ["magic_link_secret", "session_secret"])
def test_production_needs_both_secrets(missing: str) -> None:
    with pytest.raises(AuthConfigError, match=missing):
        resolve_auth_config(_core(Environment.PRODUCTION), _production_ready(**{missing: None}))


def test_production_needs_strong_secrets_redis_and_https() -> None:
    with pytest.raises(AuthConfigError, match="at least 32"):
        resolve_auth_config(
            _core(Environment.PRODUCTION), _production_ready(session_secret=SecretStr("short"))
        )
    with pytest.raises(AuthConfigError, match="redis_url"):
        resolve_auth_config(_core(Environment.PRODUCTION, redis=False), _production_ready())
    with pytest.raises(AuthConfigError, match="https"):
        resolve_auth_config(
            _core(Environment.PRODUCTION),
            _production_ready(auth_public_base_url="http://pathcreators.example.org"),
        )


def test_local_without_magic_link_secret_derives_a_stable_key() -> None:
    settings = AuthSettings(session_secret=_secret())
    a = resolve_auth_config(_core(Environment.LOCAL, redis=False), settings)
    b = resolve_auth_config(_core(Environment.LOCAL, redis=False), settings)
    assert a.magic_link_key == b.magic_link_key != a.session_key


def test_sign_in_lifetime_is_capped_at_15_minutes() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        AuthSettings(auth_sign_in_ttl_seconds=901)


def test_public_url_follows_the_web_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PC_WEB_PORT", "59065")
    assert AuthSettings().auth_public_base_url == "http://127.0.0.1:59065"


def test_settings_are_secret_typed() -> None:
    s = AuthSettings(magic_link_secret=SecretStr("x" * 40))
    assert "x" * 40 not in repr(s)
    assert Settings().environment is Environment.TEST


def test_rate_limits_fail_closed_outside_development() -> None:
    assert resolve_auth_config(_core(Environment.LOCAL), AuthSettings()).rate_limits_fail_open
    prod = resolve_auth_config(_core(Environment.PRODUCTION), _production_ready())
    assert prod.rate_limits_fail_open is False
