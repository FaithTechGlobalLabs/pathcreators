"""Help-request emails (TBX-04): a new request, an assignment, an update for the member.

All best effort: the request (or the change) stands even if an email fails, and a failure is
logged without an address. Emails carry the team's and the event's names and a link, never the
member's message or doctor report: those stay behind sign-in, on the console.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

import structlog

from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.help", "email_templates")


def console_url(public_base_url: str) -> str:
    return f"{public_base_url.rstrip('/')}/console"


def team_url(public_base_url: str, team_id: uuid.UUID) -> str:
    return f"{public_base_url.rstrip('/')}/teams/{team_id}"


async def _send(email: EmailService, template: str, to: str, **context: object) -> bool:
    try:
        await email.send_template(TEMPLATES, template, to=to, **context)
    except EmailDeliveryError:
        log.warning("help.email_failed", template=template)
        return False
    return True


async def send_new_request(
    email: EmailService,
    *,
    to: Iterable[str],
    event_name: str,
    team_name: str,
    with_report: bool,
    public_base_url: str,
) -> int:
    sent = 0
    for address in to:
        sent += await _send(
            email,
            "help_new",
            address,
            event_name=event_name,
            team_name=team_name,
            with_report=with_report,
            link=console_url(public_base_url),
        )
    return sent


async def send_assigned(
    email: EmailService,
    *,
    to: str,
    assigned_by: str,
    event_name: str,
    team_name: str,
    public_base_url: str,
) -> bool:
    return await _send(
        email,
        "help_assigned",
        to,
        assigned_by=assigned_by,
        event_name=event_name,
        team_name=team_name,
        link=console_url(public_base_url),
    )


async def send_update(
    email: EmailService,
    *,
    to: str,
    resolved: bool,
    manager: str,
    team_name: str,
    team_id: uuid.UUID,
    note: str | None,
    public_base_url: str,
) -> bool:
    return await _send(
        email,
        "help_update",
        to,
        resolved=resolved,
        manager=manager,
        team_name=team_name,
        note=note or "",
        link=team_url(public_base_url, team_id),
    )
