"""The transfer notice (E13.S2): when the leader asks to move the repository, every member is
told by email and may cancel during the notice period. Best effort: the request stands if an
email fails, and a failure is logged without an address."""

from __future__ import annotations

import uuid

import structlog

from pathcreators.event_close.reminders import when_long, when_short
from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates
from pathcreators.team_close.service import TransferNotice

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.team_close", "email_templates")


def team_url(public_base_url: str, team_id: uuid.UUID) -> str:
    return f"{public_base_url.rstrip('/')}/teams/{team_id}"


async def send_transfer_notice(
    email: EmailService, notice: TransferNotice, *, team_id: uuid.UUID, public_base_url: str
) -> int:
    sent = 0
    for address in notice.to:
        try:
            await email.send_template(
                TEMPLATES,
                "transfer_notice",
                to=address,
                team_name=notice.team_name,
                leader_name=notice.leader_name,
                github_login=notice.github_login,
                when=when_long(notice.notice_until, notice.timezone),
                when_short=when_short(notice.notice_until, notice.timezone),
                link=team_url(public_base_url, team_id),
            )
        except EmailDeliveryError:
            log.warning("team_close.notice_email_failed")
            continue
        sent += 1
    return sent
