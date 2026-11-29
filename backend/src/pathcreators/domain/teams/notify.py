"""Team emails, sent with the E04.S1 email service and this feature's own templates.

**The invite email says as little as it can** (REG-02): the event's name (set by FaithTech
staff), a link and when it stops working. It never carries the team's name, the leader's name
or anyone's address: those are text other people typed, and an email from PathCreators must
not become a way to put someone else's words in front of a stranger. The join page shows the
team and its leader once the person opens the link.

Nothing here logs an address or a token.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from zoneinfo import ZoneInfo

import structlog

from pathcreators.domain.events.models import Event
from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.domain.teams", "email_templates")
JOIN_PATH = "/join"
TEAMS_PATH = "/teams"


def join_url(public_base_url: str, token: str) -> str:
    """The token rides in the fragment, which browsers never send to a server or in a
    Referer header, so it stays out of access logs."""
    return f"{public_base_url.rstrip('/')}{JOIN_PATH}#token={token}"


def _when(moment: datetime, event: Event) -> str:
    local = moment.astimezone(ZoneInfo(event.timezone))
    return f"{local:%A} {local.day} {local:%B %Y, %H:%M} ({event.timezone})"


async def send_invite(
    email: EmailService,
    *,
    to: str,
    event: Event,
    link: str,
    expires_at: datetime,
) -> None:
    """Raises ``EmailDeliveryError`` (already logged by the service) if it can't be sent."""
    await email.send_template(
        TEMPLATES,
        "team_invite",
        to=to,
        event_name=event.name,
        link=link,
        expires=_when(expires_at, event),
    )


async def send_withdrawn(
    email: EmailService,
    *,
    to: Iterable[str],
    event: Event,
    team_name: str,
    public_base_url: str,
) -> int:
    """Tell each member their team was withdrawn. Best effort: the withdrawal stands even if
    an email fails. Returns how many were sent."""
    sent = failed = 0
    for address in to:
        try:
            await email.send_template(
                TEMPLATES,
                "team_withdrawn",
                to=address,
                event_name=event.name,
                team_name=team_name,
                link=f"{public_base_url.rstrip('/')}{TEAMS_PATH}",
            )
            sent += 1
        except EmailDeliveryError:
            failed += 1
    if failed:
        log.warning("teams.withdrawn_email_failed", failed=failed, sent=sent)
    return sent


def team_url(public_base_url: str, team_id: uuid.UUID) -> str:
    return f"{public_base_url.rstrip('/')}{TEAMS_PATH}/{team_id}"


async def send_decision(
    email: EmailService,
    *,
    to: str,
    approved: bool,
    event: Event,
    team_name: str,
    team_id: uuid.UUID,
    reason: str | None,
    public_base_url: str,
) -> bool:
    """Tell the leader their team was approved or rejected (E05.S4), with the manager's
    reason. Best effort: the decision stands even if the email fails. Returns whether it was
    sent."""
    if not to:
        return False
    try:
        await email.send_template(
            TEMPLATES,
            "team_approved" if approved else "team_rejected",
            to=to,
            event_name=event.name,
            team_name=team_name,
            reason=reason or "",
            link=team_url(public_base_url, team_id),
        )
    except EmailDeliveryError:
        log.warning("teams.decision_email_failed", approved=approved)
        return False
    return True
