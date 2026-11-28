"""Outgoing email: one transport interface, file-based templates, one service.

* ``EmailTransport`` is the interface. ``SmtpTransport`` talks to any SMTP server (Mailpit
  locally, a transactional provider in staging and production). ``InMemoryTransport`` keeps
  messages in a list, for tests.
* Templates are files owned by the feature that sends them (zones.md: "templates are
  per-file, private"). A feature keeps ``<name>.subject.txt``, ``<name>.txt`` and optionally
  ``<name>.html`` in its own folder and renders them with ``EmailTemplates``.
* ``EmailService`` renders a template and sends it with the configured transport.

Example::

    templates = EmailTemplates.for_package("pathcreators.security.auth", "email_templates")
    await email_service.send_template(templates, "sign_in", to="maya@example.org", code="123456")
"""

from pathcreators.integrations.email.message import EmailMessage
from pathcreators.integrations.email.service import (
    EmailConfigError,
    EmailService,
    build_transport,
    check_email_settings,
)
from pathcreators.integrations.email.templates import EmailTemplates, RenderedEmail
from pathcreators.integrations.email.transport import (
    EmailDeliveryError,
    EmailTransport,
    InMemoryTransport,
    SmtpTransport,
)

__all__ = [
    "EmailConfigError",
    "EmailDeliveryError",
    "EmailMessage",
    "EmailService",
    "EmailTemplates",
    "EmailTransport",
    "InMemoryTransport",
    "RenderedEmail",
    "SmtpTransport",
    "build_transport",
    "check_email_settings",
]
