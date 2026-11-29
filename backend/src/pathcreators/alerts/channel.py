"""An event's chat webhook: set, replace, remove, never read back (E12.S3.T1, NFR-01).

A Slack-compatible incoming-webhook URL is a secret: anyone who has it can post to the
channel. So it is stored sealed in the org-credential store (kind ``other``, named
``alert-webhook-<event id>``), and ``alert_channels`` only points at it. The API and the
console say whether a webhook is set and since when, never the URL. Only the delivery
subscriber opens it, in memory, to post.

Replacing rotates the same credential (a new version); removing unlinks it from the event (the
credential store keeps no delete; the sealed value is never used again and an admin can see it
in the credential list by name). Every change is audited (``alert.webhook_set``,
``alert.webhook_removed``, plus the store's own ``credential.created`` / ``rotated``).

Functions here never commit.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.alerts.models import AlertChannel
from pathcreators.alerts.webhook_net import (
    Resolver,
    WebhookBlockedError,
    WebhookPolicy,
    resolve_checked,
    system_resolver,
)
from pathcreators.domain import audit
from pathcreators.security.credentials import CredentialStore
from pathcreators.security.credentials.models import OrgCredential
from pathcreators.settings import Environment

CREDENTIAL_KIND = "other"
WebhookUrlError = WebhookBlockedError
"""The URL can't be used. The message is plain words and never repeats the URL."""


def credential_name(event_id: uuid.UUID) -> str:
    return f"alert-webhook-{event_id.hex}"


async def check_webhook_url(
    raw: str, environment: Environment, resolver: Resolver = system_resolver
) -> str:
    """The URL, trimmed, if it is a usable webhook: the same checks as every post
    (``webhook_net.resolve_checked``: https, a public host after resolving it; locally and in
    tests http and loopback too)."""
    await resolve_checked(raw, WebhookPolicy.for_environment(environment), resolver)
    return raw.strip()


async def channel_of(db: AsyncSession, event_id: uuid.UUID) -> AlertChannel | None:
    return (
        await db.execute(select(AlertChannel).where(AlertChannel.event_id == event_id))
    ).scalar_one_or_none()


async def set_webhook(
    db: AsyncSession,
    store: CredentialStore,
    *,
    event_id: uuid.UUID,
    url: str,
    environment: Environment,
    actor_id: uuid.UUID,
    now: datetime,
    resolver: Resolver = system_resolver,
) -> AlertChannel:
    """Store (or replace) the event's webhook URL, sealed, after checking where it goes."""
    clean = await check_webhook_url(url, environment, resolver)
    actor = audit.Actor.user(actor_id)
    name = credential_name(event_id)
    existing = (
        await db.execute(select(OrgCredential).where(OrgCredential.name == name))
    ).scalar_one_or_none()
    if existing is None:
        credential = await store.create(
            db,
            name=name,
            kind=CREDENTIAL_KIND,
            value=SecretStr(clean),
            description="Chat webhook for event alerts (E12.S3)",
            actor=actor,
        )
    else:
        credential = await store.rotate(db, existing.id, value=SecretStr(clean), actor=actor)
    channel = await channel_of(db, event_id)
    replaced = channel is not None and channel.webhook_credential_id is not None
    if channel is None:
        channel = AlertChannel(id=uuid.uuid4(), event_id=event_id)
        db.add(channel)
    channel.webhook_credential_id = credential.id
    channel.webhook_set_at = now
    channel.webhook_set_by_user_id = actor_id
    await db.flush()
    await audit.record(
        db,
        actor=actor,
        action="alert.webhook_set",
        target_type="event",
        target_id=event_id,
        event_id=event_id,
        details={"replaced": replaced, "version": credential.version},
    )
    return channel


async def remove_webhook(db: AsyncSession, *, event_id: uuid.UUID, actor_id: uuid.UUID) -> bool:
    """Stop posting to the event's webhook. Returns False if none was set."""
    channel = await channel_of(db, event_id)
    if channel is None or channel.webhook_credential_id is None:
        return False
    channel.webhook_credential_id = None
    channel.webhook_set_at = None
    channel.webhook_set_by_user_id = None
    await db.flush()
    await audit.record(
        db,
        actor=audit.Actor.user(actor_id),
        action="alert.webhook_removed",
        target_type="event",
        target_id=event_id,
        event_id=event_id,
        details={},
    )
    return True


async def webhook_url(
    db: AsyncSession, store: CredentialStore, event_id: uuid.UUID
) -> SecretStr | None:
    """The event's webhook URL, for posting only (never return or log it)."""
    channel = await channel_of(db, event_id)
    if channel is None or channel.webhook_credential_id is None:
        return None
    return await store.reveal(db, channel.webhook_credential_id)
