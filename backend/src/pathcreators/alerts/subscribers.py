"""Deliver ``alert.fired`` (E12.S3.T1): one subscriber per channel, so a failing chat webhook
is retried on its own and never re-sends the emails (outbox guarantees: each subscriber is
retried with backoff until it succeeds, up to ``PATHCREATORS_OUTBOX_MAX_ATTEMPTS``).

Each recipient is recorded as it is reached (``alert_deliveries``), so a retry after a partial
failure reaches only those who were missed. The evaluator emits ``alert.fired`` only for sends
it decided on (``evaluate.py``), so the rate limit is already applied here.
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.alerts.delivery import send_chat, send_email
from pathcreators.alerts.evaluate import FIRED_EVENT
from pathcreators.alerts.settings import AlertSettings
from pathcreators.alerts.webhook_net import PinnedWebhookSender, WebhookPolicy
from pathcreators.integrations.email import EmailService, build_transport
from pathcreators.integrations.email.settings import EmailSettings
from pathcreators.outbox import DomainEvent, subscriber
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.security.credentials import CredentialSettings, CredentialStore, MasterKeyError
from pathcreators.settings import Settings, get_settings

log = structlog.get_logger(__name__)


def _ids(event: DomainEvent) -> tuple[uuid.UUID, uuid.UUID]:
    return uuid.UUID(str(event.payload["alert_id"])), uuid.UUID(str(event.payload["send_id"]))


def webhook_sender() -> PinnedWebhookSender:
    return PinnedWebhookSender(
        WebhookPolicy.for_environment(get_settings(Settings).environment),
        timeout_seconds=get_settings(AlertSettings).alerts_webhook_timeout_seconds,
    )


@subscriber(FIRED_EVENT, name="alerts-email")
async def email_managers(db: AsyncSession, event: DomainEvent) -> None:
    email = EmailService(
        build_transport(get_settings(EmailSettings), get_settings(Settings).environment)
    )
    try:
        await send_email(
            db,
            *_ids(event),
            email=email,
            public_base_url=get_settings(AuthSettings).auth_public_base_url,
            attempt=event.attempt,
        )
    finally:
        await email.close()


def credential_store() -> CredentialStore | None:
    try:
        return CredentialStore(get_settings(CredentialSettings).keyring())
    except MasterKeyError as error:
        log.error("alerts.credentials_unavailable", reason=str(error))
        return None


@subscriber(FIRED_EVENT, name="alerts-chat")
async def post_to_chat(db: AsyncSession, event: DomainEvent) -> None:
    await send_chat(
        db,
        *_ids(event),
        store=credential_store(),
        sender=webhook_sender(),
        public_base_url=get_settings(AuthSettings).auth_public_base_url,
        attempt=event.attempt,
    )
