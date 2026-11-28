"""The email service: templates, the in-memory transport and SMTP (E04.S1.T1)."""

from __future__ import annotations

import asyncio
import email
from email.message import EmailMessage as MimeMessage
from email.message import Message
from email.policy import default as default_policy
from pathlib import Path
from typing import cast

import jinja2
import pytest

from pathcreators.integrations.email import (
    EmailDeliveryError,
    EmailMessage,
    EmailService,
    EmailTemplates,
    InMemoryTransport,
    SmtpTransport,
    build_transport,
)
from pathcreators.integrations.email.settings import EmailSettings
from pathcreators.settings import Environment


def _templates(tmp_path: Path, files: dict[str, str]) -> EmailTemplates:
    for name, body in files.items():
        (tmp_path / name).write_text(body)
    return EmailTemplates(jinja2.FileSystemLoader(tmp_path))


def test_templates_render_subject_text_and_escaped_html(tmp_path: Path) -> None:
    templates = _templates(
        tmp_path,
        {
            "hello.subject.txt": "Hello {{ name }}\n",
            "hello.txt": "Hi {{ name }}, open {{ link }}\n",
            "hello.html": "<p>Hi {{ name }}</p>",
        },
    )
    rendered = templates.render("hello", name="<Maya>", link="https://x.test/a?b=1&c=2")
    assert rendered.subject == "Hello <Maya>"
    assert rendered.text == "Hi <Maya>, open https://x.test/a?b=1&c=2\n"
    assert rendered.html == "<p>Hi &lt;Maya&gt;</p>"


def test_missing_values_fail_loudly_and_html_is_optional(tmp_path: Path) -> None:
    templates = _templates(tmp_path, {"t.subject.txt": "S", "t.txt": "{{ missing }}"})
    with pytest.raises(jinja2.UndefinedError):
        templates.render("t")
    assert _templates(tmp_path, {"t.txt": "plain"}).render("t").html is None


def test_the_sign_in_template_follows_the_voice_guide() -> None:
    templates = EmailTemplates.for_package("pathcreators.security.auth", "email_templates")
    rendered = templates.render(
        "sign_in", code="123456", link="http://127.0.0.1/sign-in/link#token=abc", minutes=15
    )
    assert rendered.subject == "123456 is your PathCreators sign-in code"
    assert "123456" in rendered.text.splitlines()[2]  # near the top, for notifications
    assert "15 minutes" in rendered.text
    assert rendered.html is not None
    assert 'href="http://127.0.0.1/sign-in/link#token=abc"' in rendered.html
    assert "<script" not in rendered.html
    assert "src=" not in rendered.html
    for word in ("log in", "authenticate", "Oops", "!"):
        assert word not in rendered.text


async def test_service_sends_rendered_templates_through_the_transport(tmp_path: Path) -> None:
    transport = InMemoryTransport()
    service = EmailService(transport)
    templates = _templates(tmp_path, {"t.subject.txt": "Code {{ c }}", "t.txt": "{{ c }}"})
    await service.send_template(templates, "t", to="maya@example.org", c="42")
    assert transport.messages_to("maya@example.org") == [
        EmailMessage(to="maya@example.org", subject="Code 42", text="42", html=None)
    ]


def test_memory_transport_is_refused_outside_tests() -> None:
    settings = EmailSettings(email_transport="memory")
    assert isinstance(build_transport(settings, Environment.TEST), InMemoryTransport)
    for environment in (Environment.STAGING, Environment.PRODUCTION):
        with pytest.raises(ValueError, match="memory"):
            build_transport(settings, environment)
    real = EmailSettings(
        smtp_host="smtp.example.org", email_from_address="no-reply@pathcreators.example.org"
    )
    assert isinstance(build_transport(real, Environment.PRODUCTION), SmtpTransport)


def test_smtp_port_follows_the_mailpit_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PC_MAILPIT_SMTP_PORT", "59062")
    assert EmailSettings().smtp_port == 59062


class FakeSmtpServer:
    """Just enough SMTP to receive one message: stands in for Mailpit or a provider."""

    def __init__(self) -> None:
        self.messages: list[Message] = []
        self.envelope: list[str] = []
        self._server: asyncio.Server | None = None

    async def __aenter__(self) -> int:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        port: int = self._server.sockets[0].getsockname()[1]
        return port

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def reply(line: str) -> None:
            writer.write(f"{line}\r\n".encode())

        reply("220 fake ESMTP")
        while line := (await reader.readline()).decode():
            verb = line[:4].upper()
            if verb in ("EHLO", "HELO"):
                reply("250 fake")
            elif verb in ("MAIL", "RCPT"):
                self.envelope.append(line.strip())
                reply("250 OK")
            elif verb == "DATA":
                reply("354 go ahead")
                await writer.drain()
                data = b""
                while (chunk := await reader.readline()) != b".\r\n":
                    data += chunk
                self.messages.append(email.message_from_bytes(data, policy=default_policy))
                reply("250 queued")
            elif verb == "QUIT":
                reply("221 bye")
                await writer.drain()
                break
            else:
                reply("502 not implemented")
            await writer.drain()
        writer.close()


async def test_smtp_transport_delivers_text_and_html() -> None:
    server = FakeSmtpServer()
    async with server as port:
        transport = SmtpTransport(
            EmailSettings(smtp_port=port, email_from_address="no-reply@pathcreators.example.org")
        )
        await transport.send(
            EmailMessage(
                to="maya@example.org", subject="123456 is your code", text="Hi", html="<p>Hi</p>"
            )
        )
    [message] = server.messages
    assert message["To"] == "maya@example.org"
    assert message["Subject"] == "123456 is your code"
    assert message["From"] == "PathCreators <no-reply@pathcreators.example.org>"
    assert "@pathcreators.example.org>" in message["Message-ID"]
    parts = {
        p.get_content_type(): cast(MimeMessage, p).get_content().strip()
        for p in message.walk()
        if not p.is_multipart()
    }
    assert parts == {"text/plain": "Hi", "text/html": "<p>Hi</p>"}
    assert any("maya@example.org" in line for line in server.envelope)


async def test_smtp_failures_never_leak_server_details() -> None:
    transport = SmtpTransport(EmailSettings(smtp_port=1, smtp_timeout_seconds=1))
    with pytest.raises(EmailDeliveryError) as info:
        await transport.send(EmailMessage(to="maya@example.org", subject="s", text="t"))
    assert str(info.value).startswith("SMTP delivery failed: ")
    assert "maya" not in str(info.value)


def test_smtp_rejects_both_tls_modes() -> None:
    with pytest.raises(ValueError, match="either"):
        SmtpTransport(EmailSettings(smtp_ssl=True, smtp_starttls=True))
