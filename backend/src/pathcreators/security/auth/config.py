"""Turn settings into the effective auth configuration, refusing unsafe combinations.

The API calls ``resolve_auth_config`` at start-up, so a misconfigured staging or production
deployment fails to start instead of running insecurely:

* the dev-only local login can only be on in the ``local`` environment, with a loopback
  ``http://`` public URL;
* cookies can only drop ``Secure`` for ``http://127.0.0.1`` / ``http://localhost`` in local
  development or tests;
* staging and production need ``magic_link_secret``, ``session_secret`` and ``redis_url``.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

import structlog

from pathcreators.security.auth.settings import AuthSettings
from pathcreators.settings import Environment, Settings

log = structlog.get_logger(__name__)

DEV_ENVIRONMENTS = (Environment.LOCAL, Environment.TEST)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MIN_SECRET_LENGTH = 32


class AuthConfigError(RuntimeError):
    """The auth settings are unsafe for this environment. The API refuses to start."""


@dataclass(frozen=True)
class AuthConfig:
    environment: Environment
    public_base_url: str
    cookie_secure: bool
    magic_link_key: bytes
    session_key: bytes
    redis_url: str | None
    dev_login_enabled: bool
    sign_in_ttl_seconds: int
    code_max_attempts: int
    rate_limit_window_seconds: int
    start_limit_per_email_ip: int
    start_limit_per_email: int
    start_limit_per_ip: int
    code_limit_per_email_ip: int
    code_limit_per_email: int
    verify_limit_per_ip: int
    session_idle_seconds: int
    session_absolute_seconds: int

    @property
    def rate_limits_fail_open(self) -> bool:
        """Only local/test let sign-in through when the rate-limit store is down."""
        return self.environment in DEV_ENVIRONMENTS

    @property
    def session_cookie(self) -> str:
        # __Host- needs Secure; it pins the cookie to this host and Path=/ (no subdomain tossing).
        return "__Host-pc_session" if self.cookie_secure else "pc_session"

    @property
    def csrf_cookie(self) -> str:
        return "__Host-pc_csrf" if self.cookie_secure else "pc_csrf"


def is_loopback_http(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "http" and (parts.hostname or "") in LOOPBACK_HOSTS


def _key(
    name: str, value: str | None, environment: Environment, *, fallback: bytes | None = None
) -> bytes:
    if value:
        if environment not in DEV_ENVIRONMENTS and len(value) < MIN_SECRET_LENGTH:
            raise AuthConfigError(f"{name} must be at least {MIN_SECRET_LENGTH} characters")
        return value.encode()
    if environment not in DEV_ENVIRONMENTS:
        raise AuthConfigError(f"{name} is required in {environment.value} (secret file {name})")
    if fallback is not None:
        return fallback
    log.warning("auth.secret_missing_using_ephemeral", secret=name, hint="run just init-secrets")
    return secrets.token_bytes(32)


def resolve_auth_config(core: Settings, auth: AuthSettings) -> AuthConfig:
    environment = core.environment
    base_url = auth.auth_public_base_url.rstrip("/")
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise AuthConfigError("auth_public_base_url must be an http(s) URL")
    dev = environment in DEV_ENVIRONMENTS
    loopback = is_loopback_http(base_url)
    if not dev and parts.scheme != "https":
        raise AuthConfigError(f"auth_public_base_url must use https in {environment.value}")

    if auth.auth_cookie_secure is None:
        cookie_secure = not (dev and loopback)
    else:
        cookie_secure = auth.auth_cookie_secure
        if not cookie_secure and not (dev and loopback):
            raise AuthConfigError(
                "auth_cookie_secure=false is only allowed for http://127.0.0.1 in local development"
            )

    if auth.auth_dev_login_enabled and not (environment is Environment.LOCAL and loopback):
        raise AuthConfigError(
            "auth_dev_login_enabled is for local development only "
            f"(environment={environment.value}); remove PATHCREATORS_AUTH_DEV_LOGIN_ENABLED"
        )

    redis_url = core.redis_url.get_secret_value() if core.redis_url else None
    if redis_url is None and not dev:
        raise AuthConfigError(f"redis_url is required in {environment.value} (rate limits)")

    session_key = _key(
        "session_secret",
        auth.session_secret.get_secret_value() if auth.session_secret else None,
        environment,
    )
    # Locally, a missing magic_link_secret is derived from session_secret (which
    # `just init-secrets` always creates), so links survive API reloads.
    magic_link_key = _key(
        "magic_link_secret",
        auth.magic_link_secret.get_secret_value() if auth.magic_link_secret else None,
        environment,
        fallback=hmac.new(session_key, b"pathcreators:magic-link:v1", hashlib.sha256).digest(),
    )
    if auth.auth_session_absolute_seconds < auth.auth_session_idle_seconds:
        raise AuthConfigError("auth_session_absolute_seconds must be >= the idle lifetime")

    return AuthConfig(
        environment=environment,
        public_base_url=base_url,
        cookie_secure=cookie_secure,
        magic_link_key=magic_link_key,
        session_key=session_key,
        redis_url=redis_url,
        dev_login_enabled=auth.auth_dev_login_enabled,
        sign_in_ttl_seconds=auth.auth_sign_in_ttl_seconds,
        code_max_attempts=auth.auth_code_max_attempts,
        rate_limit_window_seconds=auth.auth_rate_limit_window_seconds,
        start_limit_per_email_ip=auth.auth_start_limit_per_email_ip,
        start_limit_per_email=auth.auth_start_limit_per_email,
        start_limit_per_ip=auth.auth_start_limit_per_ip,
        code_limit_per_email_ip=auth.auth_code_limit_per_email_ip,
        code_limit_per_email=auth.auth_code_limit_per_email,
        verify_limit_per_ip=auth.auth_verify_limit_per_ip,
        session_idle_seconds=auth.auth_session_idle_seconds,
        session_absolute_seconds=auth.auth_session_absolute_seconds,
    )
