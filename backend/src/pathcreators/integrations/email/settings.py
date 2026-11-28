"""Email settings (the settings extension point; see pathcreators.settings).

Locally the defaults send to Mailpit from the compose stack: ``just up`` exports
``PC_MAILPIT_SMTP_PORT`` and the API inherits it, so a moved port just works.
In staging and production set ``PATHCREATORS_SMTP_HOST``, ``PATHCREATORS_SMTP_PORT``,
``PATHCREATORS_SMTP_USERNAME``, ``PATHCREATORS_SMTP_STARTTLS`` (or ``_SMTP_SSL``) and
``PATHCREATORS_EMAIL_FROM_ADDRESS``; the password is the secret file ``smtp_password``.
Staging and production refuse to start with the default host or from-address, or with a
password over an unencrypted connection (``service.check_email_settings``).
"""

from __future__ import annotations

import os
from typing import Literal

from pydantic import Field, SecretStr

from pathcreators.settings import ModuleSettings

DEFAULT_MAILPIT_SMTP_PORT = 58025
DEFAULT_SMTP_HOST = "127.0.0.1"
DEFAULT_FROM_ADDRESS = "no-reply@pathcreators.localhost"


def _default_smtp_port() -> int:
    return int(os.environ.get("PC_MAILPIT_SMTP_PORT") or DEFAULT_MAILPIT_SMTP_PORT)


class EmailSettings(ModuleSettings):
    email_transport: Literal["smtp", "memory"] = "smtp"
    """``memory`` keeps messages in the process (tests only; refused in staging/production)."""

    email_from_address: str = DEFAULT_FROM_ADDRESS
    email_from_name: str = "PathCreators"

    smtp_host: str = DEFAULT_SMTP_HOST
    smtp_port: int = Field(default_factory=_default_smtp_port)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    """Secret file ``smtp_password``. Mailpit needs none."""
    smtp_starttls: bool = False
    """Upgrade the connection with STARTTLS (usually port 587)."""
    smtp_ssl: bool = False
    """Implicit TLS from the first byte (usually port 465)."""
    smtp_timeout_seconds: float = 10.0
