"""Transports: how a rendered message leaves the process."""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from email.message import EmailMessage as MimeMessage
from email.utils import formataddr, make_msgid
from typing import Protocol

from pathcreators.integrations.email.message import EmailMessage
from pathcreators.integrations.email.settings import EmailSettings


class EmailDeliveryError(RuntimeError):
    """The transport could not hand the message over. The message never holds secrets."""


class EmailTransport(Protocol):
    async def send(self, message: EmailMessage) -> None:
        """Deliver one message or raise ``EmailDeliveryError``."""
        ...

    async def close(self) -> None:
        """Release resources (connections). Safe to call more than once."""
        ...


class InMemoryTransport:
    """Keeps every message in ``outbox``. For tests; never configured outside local/test."""

    def __init__(self) -> None:
        self.outbox: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.outbox.append(message)

    async def close(self) -> None:
        return None

    def messages_to(self, address: str) -> list[EmailMessage]:
        return [m for m in self.outbox if m.to == address]


class SmtpTransport:
    """Plain SMTP with optional STARTTLS or implicit TLS and optional login.

    One connection per message, run in a worker thread so the event loop never blocks. That
    is plenty for sign-in volumes; a pooled or provider-API transport can replace it behind
    the same interface.
    """

    def __init__(self, settings: EmailSettings) -> None:
        if settings.smtp_ssl and settings.smtp_starttls:
            raise ValueError("Set either smtp_ssl or smtp_starttls, not both")
        self._settings = settings

    def build_mime(self, message: EmailMessage) -> MimeMessage:
        s = self._settings
        mime = MimeMessage()
        mime["From"] = formataddr((s.email_from_name, s.email_from_address))
        mime["To"] = message.to
        mime["Subject"] = message.subject
        domain = s.email_from_address.rpartition("@")[2] or None
        mime["Message-ID"] = make_msgid(domain=domain)
        mime.set_content(message.text)
        if message.html is not None:
            mime.add_alternative(message.html, subtype="html")
        return mime

    def _send_sync(self, mime: MimeMessage) -> None:
        s = self._settings
        context = ssl.create_default_context()
        smtp: smtplib.SMTP
        if s.smtp_ssl:
            smtp = smtplib.SMTP_SSL(
                s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds, context=context
            )
        else:
            smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        with smtp:
            if s.smtp_starttls:
                smtp.starttls(context=context)
            if s.smtp_username:
                password = s.smtp_password.get_secret_value() if s.smtp_password else ""
                smtp.login(s.smtp_username, password)
            smtp.send_message(mime)

    async def send(self, message: EmailMessage) -> None:
        mime = self.build_mime(message)
        try:
            await asyncio.to_thread(self._send_sync, mime)
        except (OSError, smtplib.SMTPException) as exc:
            # The type only: server replies can echo addresses or credentials.
            raise EmailDeliveryError(f"SMTP delivery failed: {type(exc).__name__}") from None

    async def close(self) -> None:
        return None
