"""Deliver one alert send: an email to each manager, and a chat message to the event's webhook
if it has one (E12.S3.T1, OPS-04 "alerts go to the event's managers").

**Who.** An event's alert goes to ``help.service.managers_to_tell``: the managers of the event,
or, if it has none of its own, the managers of every event (the people the help inbox emails).
A platform alert (an upstream, no event) goes once to ``platform_managers``: admins and the
managers of every event. A total AI outage (``rules.outage_condition``: no upstream is
healthy) also goes to the managers and the chat webhook of every event whose AI access is open
now (``open_events``): builders there feel it at once, and a manager of one event isn't on the
platform list. One upstream failing while others serve stays with the platform's managers.
Other platform alerts have no chat webhook (webhooks are per event).

**Once per recipient.** Each recipient that got a send is recorded in ``alert_deliveries``
the moment the email leaves, in its own transaction. If some emails fail, the subscriber
raises so the outbox retries, and the retry skips everyone already recorded: nobody gets the
same alert twice, and nobody is skipped because someone else's address failed.

**Chat.** Slack's incoming-webhook format, ``{"text": "..."}``, which Slack, Mattermost,
Rocket.Chat, Microsoft Teams workflows and Discord's ``/slack`` endpoints accept. Everything
interpolated is escaped as Slack asks (``&``, ``<``, ``>``), so a team named ``<!channel>`` or
``<https://evil|x>`` shows as text, never as a mention or a link. Posting goes through
``webhook_net.PinnedWebhookSender`` (SSRF checks on every post). Names (team, builder, event)
leave PathCreators for the configured chat service; the privacy notes say so.

Each delivery is audited (``alert.delivered``: channel and a count, never an address).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import structlog
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.alerts.channel import channel_of, webhook_url
from pathcreators.alerts.messages import AlertNames, AlertText, describe
from pathcreators.alerts.models import TOKEN_KINDS, AlertDelivery, AlertKind, AlertState
from pathcreators.alerts.rules import is_total_outage
from pathcreators.alerts.webhook_net import WebhookError
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Team
from pathcreators.domain.users.models import RoleGrant, User
from pathcreators.domain.users.roles import Role
from pathcreators.help.service import managers_to_tell
from pathcreators.integrations.email import EmailDeliveryError, EmailService, EmailTemplates
from pathcreators.security.credentials import CredentialStore

log = structlog.get_logger(__name__)

TEMPLATES = EmailTemplates.for_package("pathcreators.alerts", "email_templates")
ACTOR = audit.Actor.system("alerts")
CHAT_PREFIX = "PathCreators alert"
PLATFORM_NAME = "the PathCreators platform"
CHAT_RECIPIENT = "webhook"
EVENT_BECAUSE = "You get this because AI access is open for {event}, which you manage."

__all__ = ["AlertDeliveryError", "WebhookError", "send_chat", "send_email", "slack_escape"]


class AlertDeliveryError(RuntimeError):
    """Not everyone could be reached on a channel; the outbox retries the rest."""


class WebhookSender(Protocol):
    async def post(self, url: str, payload: dict[str, Any]) -> None: ...


def slack_escape(text: str) -> str:
    """Text as Slack's message format wants it: ``&``, ``<`` and ``>`` escaped, so nothing
    interpolated can become a mention, a channel ping or a link."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@dataclass(frozen=True)
class Composed:
    state: AlertState
    event: Event | None
    text: AlertText
    link: str

    @property
    def event_name(self) -> str:
        return self.event.name if self.event is not None else PLATFORM_NAME

    @property
    def because(self) -> str:
        if self.event is None:
            return "You get this because you look after the PathCreators platform."
        return f"You get this because you manage {self.event.name}."

    @property
    def is_outage(self) -> bool:
        return self.event is None and is_total_outage(self.state.kind, self.state.subject)

    def chat_payload(self) -> dict[str, Any]:
        e = slack_escape
        lines = [
            f"*{CHAT_PREFIX} · {e(self.event_name)}*",
            f"{e(self.text.headline)}.",
            e(self.text.detail),
            e(self.text.next_step),
            f"Console: {e(self.link)}",
        ]
        return {"text": "\n".join(lines)}


def console_link(public_base_url: str) -> str:
    return f"{public_base_url.rstrip('/')}/console"


async def platform_managers(db: AsyncSession) -> list[User]:
    """Who hears about the shared platform: admins and managers of every event."""
    rows = await db.scalars(
        select(User)
        .join(RoleGrant, RoleGrant.user_id == User.id)
        .where(
            or_(
                RoleGrant.role == Role.ADMIN.value,
                (RoleGrant.role == Role.EVENT_MANAGER.value) & RoleGrant.event_id.is_(None),
            ),
            User.disabled_at.is_(None),
        )
        .distinct()
    )
    return list(rows)


async def open_events(db: AsyncSession, now: datetime | None = None) -> list[Event]:
    """Events whose AI access is open now."""
    now = now or datetime.now(UTC)
    rows = await db.scalars(
        select(Event)
        .where(Event.window_opens_at <= now, Event.window_closes_at > now)
        .order_by(Event.window_opens_at, Event.id)
    )
    return list(rows)


async def _recipients(db: AsyncSession, composed: Composed) -> list[tuple[User, str]]:
    """Who gets this alert by email, each with the line saying why."""
    if composed.event is not None:
        return [(u, composed.because) for u in await managers_to_tell(db, composed.event.id)]
    found = {u.id: (u, composed.because) for u in await platform_managers(db)}
    if composed.is_outage:
        for event in await open_events(db):
            for user in await managers_to_tell(db, event.id):
                found.setdefault(user.id, (user, EVENT_BECAUSE.format(event=event.name)))
    return list(found.values())


async def names_for(db: AsyncSession, state: AlertState, event: Event | None) -> AlertNames:
    team = await db.get(Team, state.team_id) if state.team_id is not None else None
    builder: str | None = None
    if AlertKind(state.kind) in TOKEN_KINDS:
        raw = (state.details or {}).get("builder_user_id")
        if raw:
            user = await db.get(User, uuid.UUID(str(raw)))
            builder = user.display_name if user is not None else None
    return AlertNames(
        event=event.name if event is not None else PLATFORM_NAME,
        team=team.name if team else None,
        builder=builder,
    )


async def compose(db: AsyncSession, alert_id: uuid.UUID, public_base_url: str) -> Composed | None:
    """The alert's words, read now; None if the alert is gone."""
    state = await db.get(AlertState, alert_id)
    if state is None:
        return None
    event = await db.get(Event, state.event_id) if state.event_id is not None else None
    names = await names_for(db, state, event)
    return Composed(
        state=state,
        event=event,
        text=describe(state.kind, state.subject, dict(state.details or {}), names),
        link=console_link(public_base_url),
    )


async def _reached(db: AsyncSession, send_id: uuid.UUID, channel: str) -> set[str]:
    return set(
        await db.scalars(
            select(AlertDelivery.recipient).where(
                AlertDelivery.send_id == send_id, AlertDelivery.channel == channel
            )
        )
    )


def _receipt(send_id: uuid.UUID, channel: str, recipient: str) -> Any:
    return (
        insert(AlertDelivery)
        .values(
            id=uuid.uuid4(),
            send_id=send_id,
            channel=channel,
            recipient=recipient,
            delivered_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(constraint="uq_alert_deliveries_once")
    )


async def _record_now(db: AsyncSession, send_id: uuid.UUID, channel: str, recipient: str) -> None:
    """Record one recipient in its own transaction, so it survives a later failure."""
    async with AsyncSession(bind=db.bind) as receipts:
        await receipts.execute(_receipt(send_id, channel, recipient))
        await receipts.commit()


async def _delivered(
    db: AsyncSession, composed: Composed, channel: str, count: int, attempt: int
) -> None:
    await audit.record(
        db,
        actor=ACTOR,
        action="alert.delivered",
        target_type="alert",
        target_id=composed.state.id,
        event_id=composed.state.event_id,
        team_id=composed.state.team_id,
        details={
            "kind": composed.state.kind,
            "channel": channel,
            "recipients": count,
            "attempt": attempt,
        },
    )


async def send_email(
    db: AsyncSession,
    alert_id: uuid.UUID,
    send_id: uuid.UUID,
    *,
    email: EmailService,
    public_base_url: str,
    attempt: int = 1,
) -> int:
    """Email every recipient not yet reached for this send. Returns how many emails left now;
    raises ``AlertDeliveryError`` if any recipient couldn't be emailed (the retry sends only
    to them)."""
    composed = await compose(db, alert_id, public_base_url)
    if composed is None:
        return 0
    managers = await _recipients(db, composed)
    if not managers:
        log.warning("alerts.no_managers", event_id=str(composed.state.event_id))
        return 0
    already = await _reached(db, send_id, "email")
    sent = failed = 0
    for manager, because in sorted(managers, key=lambda m: str(m[0].id)):
        if str(manager.id) in already:
            continue
        try:
            await email.send_template(
                TEMPLATES,
                "alert",
                to=manager.email,
                headline=composed.text.headline,
                detail=composed.text.detail,
                next_step=composed.text.next_step,
                link=composed.link,
                because=because,
            )
        except EmailDeliveryError:
            log.warning("alerts.email_failed", kind=composed.state.kind)
            failed += 1
            continue
        await _record_now(db, send_id, "email", str(manager.id))
        sent += 1
    if sent:
        await _delivered(db, composed, "email", sent, attempt)
    if failed:
        raise AlertDeliveryError(f"{failed} alert email(s) could not be sent; they are retried")
    return sent


async def send_chat(
    db: AsyncSession,
    alert_id: uuid.UUID,
    send_id: uuid.UUID,
    *,
    store: CredentialStore | None,
    sender: WebhookSender,
    public_base_url: str,
    attempt: int = 1,
) -> bool:
    """Post to the event's chat webhook. Returns False if there is none (or it already got this
    send); raises ``AlertDeliveryError`` if the post failed. A total AI outage is posted to
    every event with open AI access that has a webhook."""
    composed = await compose(db, alert_id, public_base_url)
    if composed is not None and composed.is_outage:
        return await _send_outage_chat(db, composed, send_id, store=store, sender=sender,
                                       attempt=attempt)  # fmt: skip
    if composed is None or composed.event is None:
        return False
    channel = await channel_of(db, composed.event.id)
    if channel is None or channel.webhook_credential_id is None:
        return False
    if CHAT_RECIPIENT in await _reached(db, send_id, "chat"):
        return False
    if store is None:
        raise AlertDeliveryError("the credential store is unavailable (no master key)")
    url = await webhook_url(db, store, composed.event.id)
    if url is None:  # pragma: no cover - checked just above
        return False
    try:
        await sender.post(url.get_secret_value(), composed.chat_payload())
    except WebhookError as error:
        log.warning("alerts.chat_failed", kind=composed.state.kind, error=str(error))
        raise AlertDeliveryError(f"chat webhook: {error}") from None
    await db.execute(_receipt(send_id, "chat", CHAT_RECIPIENT))
    await _delivered(db, composed, "chat", 1, attempt)
    return True


async def _send_outage_chat(
    db: AsyncSession,
    composed: Composed,
    send_id: uuid.UUID,
    *,
    store: CredentialStore | None,
    sender: WebhookSender,
    attempt: int,
) -> bool:
    """Post a platform outage alert to each open event's webhook, once per event (the receipt
    is ``webhook:<event id>``); a failed post is retried without re-posting the others."""
    already = await _reached(db, send_id, "chat")
    posted = failed = 0
    for event in await open_events(db):
        recipient = f"{CHAT_RECIPIENT}:{event.id.hex}"
        if recipient in already:
            continue
        channel = await channel_of(db, event.id)
        if channel is None or channel.webhook_credential_id is None:
            continue
        if store is None:
            raise AlertDeliveryError("the credential store is unavailable (no master key)")
        url = await webhook_url(db, store, event.id)
        if url is None:  # pragma: no cover - checked just above
            continue
        payload = composed.chat_payload()
        payload["text"] = payload["text"].replace(
            slack_escape(PLATFORM_NAME), slack_escape(event.name), 1
        )
        try:
            await sender.post(url.get_secret_value(), payload)
        except WebhookError as error:
            log.warning("alerts.chat_failed", kind=composed.state.kind, error=str(error))
            failed += 1
            continue
        await _record_now(db, send_id, "chat", recipient)
        posted += 1
    if posted:
        await _delivered(db, composed, "chat", posted, attempt)
    if failed:
        raise AlertDeliveryError(f"{failed} chat webhook(s) failed; they are retried")
    return posted > 0


async def send_test_chat(
    db: AsyncSession,
    event: Event,
    *,
    store: CredentialStore,
    sender: WebhookSender,
    public_base_url: str,
) -> bool:
    """Post a test message to the event's webhook. False if none is set; raises
    ``WebhookError`` if it failed."""
    url = await webhook_url(db, store, event.id)
    if url is None:
        return False
    await sender.post(
        url.get_secret_value(),
        {
            "text": f"*{CHAT_PREFIX} · {slack_escape(event.name)}*\nThis is a test. Alerts for "
            f"this event will appear here.\nConsole: {slack_escape(console_link(public_base_url))}"
        },
    )
    return True
