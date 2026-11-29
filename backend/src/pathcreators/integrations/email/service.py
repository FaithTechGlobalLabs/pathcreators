"""The email service features call: render a template, send it."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from typing import Any

import structlog

from pathcreators.integrations.email.message import EmailMessage
from pathcreators.integrations.email.settings import (
    DEFAULT_FROM_ADDRESS,
    DEFAULT_SMTP_HOST,
    EmailSettings,
)
from pathcreators.integrations.email.templates import EmailTemplates
from pathcreators.integrations.email.transport import (
    EmailDeliveryError,
    EmailTransport,
    InMemoryTransport,
    SmtpTransport,
)
from pathcreators.settings import Environment

log = structlog.get_logger(__name__)

DEV_ENVIRONMENTS = (Environment.LOCAL, Environment.TEST)
# Reserved names that never reach a mail server (RFC 2606, RFC 6761): go-live placeholders.
PLACEHOLDER_TLDS = (".invalid", ".test", ".example", ".localhost")


def is_placeholder_smtp_host(host: str) -> bool:
    """True for hosts no mail can go to: reserved TLDs, localhost, loopback, link-local or
    unspecified addresses. A bare service name (``pathcreators-mailpit``) is routable."""
    name = host.strip().rstrip(".").lower()
    if not name or name == "localhost" or name.endswith(PLACEHOLDER_TLDS):
        return True
    try:
        address = ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified or address.is_link_local


class EmailConfigError(ValueError):
    """The email settings are unsafe for this environment. The API refuses to start."""


def check_email_settings(settings: EmailSettings, environment: Environment) -> None:
    """Refuse settings that would leak credentials or send from the wrong place."""
    if environment in DEV_ENVIRONMENTS:
        return
    where = environment.value
    if settings.email_transport == "memory":
        raise EmailConfigError(f"email_transport=memory is for tests; {where} must use smtp")
    if settings.smtp_password and not (settings.smtp_starttls or settings.smtp_ssl):
        raise EmailConfigError(
            f"smtp_password is set but SMTP is unencrypted in {where}: "
            "set PATHCREATORS_SMTP_STARTTLS or PATHCREATORS_SMTP_SSL"
        )
    if settings.smtp_host == DEFAULT_SMTP_HOST:
        raise EmailConfigError(f"Set PATHCREATORS_SMTP_HOST in {where} (default is Mailpit)")
    if is_placeholder_smtp_host(settings.smtp_host):
        raise EmailConfigError(
            f"PATHCREATORS_SMTP_HOST={settings.smtp_host!r} is a placeholder no mail can reach; "
            f"set the email provider's host in {where}"
        )
    if settings.email_from_address == DEFAULT_FROM_ADDRESS:
        raise EmailConfigError(f"Set PATHCREATORS_EMAIL_FROM_ADDRESS in {where}")


def build_transport(settings: EmailSettings, environment: Environment) -> EmailTransport:
    """The transport the settings ask for, after ``check_email_settings``."""
    check_email_settings(settings, environment)
    if settings.email_transport == "memory":
        return InMemoryTransport()
    return SmtpTransport(settings)


class EmailService:
    """Sends messages. Every failure is logged at error level, counted in ``failures`` and
    passed to ``on_failure`` (the hook a metrics counter plugs into), then re-raised."""

    def __init__(
        self, transport: EmailTransport, *, on_failure: Callable[[str], None] | None = None
    ) -> None:
        self.transport = transport
        self.failures = 0
        self._on_failure = on_failure

    async def send(self, message: EmailMessage) -> None:
        try:
            await self.transport.send(message)
        except EmailDeliveryError as exc:
            self.failures += 1
            # Never the recipient or the body: they can hold sign-in codes.
            log.error("email.send_failed", error=str(exc), failures=self.failures)
            if self._on_failure is not None:
                self._on_failure(str(exc))
            raise

    async def send_template(
        self, templates: EmailTemplates, template: str, /, *, to: str, **context: Any
    ) -> None:
        rendered = templates.render(template, **context)
        await self.send(
            EmailMessage(to=to, subject=rendered.subject, text=rendered.text, html=rendered.html)
        )

    async def close(self) -> None:
        await self.transport.close()
