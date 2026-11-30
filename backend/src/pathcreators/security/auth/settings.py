"""Sign-in and session settings (the settings extension point; see pathcreators.settings).

Secrets (files in ``.secrets/``): ``magic_link_secret``, ``session_secret``, ``redis_url``.
Everything else is an environment variable ``PATHCREATORS_<FIELD>``. ``config.py`` turns
these into an ``AuthConfig`` and refuses unsafe combinations outside local development.
"""

from __future__ import annotations

import os

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings

DEFAULT_WEB_PORT = 58173
MAX_SIGN_IN_TTL_SECONDS = 15 * 60


def _default_public_base_url() -> str:
    # `just up` exports PC_WEB_PORT and the API inherits it, so a moved web port just works.
    return f"http://127.0.0.1:{os.environ.get('PC_WEB_PORT') or DEFAULT_WEB_PORT}"


class AuthSettings(ModuleSettings):
    magic_link_secret: SecretStr | None = None
    """HMAC key for sign-in link tokens and codes (ADR-006). Required in staging/production."""
    session_secret: SecretStr | None = None
    """HMAC key for CSRF tokens bound to a session. Required in staging/production."""

    auth_public_base_url: str = Field(default_factory=_default_public_base_url)
    """Where people open the web app; sign-in links point here. https outside local dev."""
    auth_cookie_secure: bool | None = None
    """Leave unset: cookies are Secure everywhere except http://127.0.0.1 in local dev."""

    auth_sign_in_ttl_seconds: int = Field(default=MAX_SIGN_IN_TTL_SECONDS, ge=60, le=900)
    """How long a sign-in link and code work. At most 15 minutes."""
    auth_code_max_attempts: int = Field(default=10, ge=1, le=20)
    """Wrong codes one sign-in email accepts before its code stops working. Its link keeps
    working, so guessing from many places can't lock the owner out."""

    auth_rate_limit_window_seconds: int = Field(default=3600, ge=60)
    auth_start_limit_per_email_ip: int = Field(default=5, ge=1)
    """Sign-in emails per address from one IP per window."""
    auth_start_limit_per_email: int = Field(default=20, ge=1)
    """Sign-in emails per address per window from anywhere: caps inbox flooding."""
    auth_start_limit_per_ip: int = Field(default=1000, ge=1)
    """Sign-in requests per IP per window. A ceiling against bulk abuse only: a whole venue
    signs in from one NAT address (E14.S6 R-14), so the targeted limits are per address."""
    auth_code_limit_per_email_ip: int = Field(default=5, ge=1)
    """Code attempts per address from one IP per window, across sign-in emails."""
    auth_code_limit_per_email: int = Field(default=20, ge=1)
    """Code attempts per address per window from anywhere, across sign-in emails."""
    auth_verify_limit_per_ip: int = Field(default=3000, ge=1)
    """Code and link attempts per IP per window (a link preview and its use count twice). A
    ceiling for one venue NAT; code guessing is capped per address (``auth_code_limit_*``)."""

    auth_session_idle_seconds: int = Field(default=7 * 24 * 3600, ge=300)
    auth_session_absolute_seconds: int = Field(default=30 * 24 * 3600, ge=300)

    auth_dev_login_enabled: bool = False
    """Sign in as anyone without email. Local development only: the API refuses to start
    with this on in any other environment, or with a non-loopback public URL."""
