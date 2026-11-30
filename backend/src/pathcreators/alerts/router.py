"""/api/alerts: an event's alerts, misuse flags and chat webhook, for its managers (E12.S3,
OPS-04, NFR-04).

* ``GET  /events/{event_id}``: active alerts first, then the last 24 hours; builder sign-ins
  flagged as misused (one token from many networks, bursts) with whether they are signed out
  or paused; and whether a chat webhook is set (never its URL).
* ``PUT  /events/{event_id}/webhook`` ``{"url": ...}``: set or replace the chat webhook
  (stored sealed in the credential store; write-only). ``DELETE`` removes it.
* ``POST /events/{event_id}/webhook/test``: post a test message, to check it works.
* ``POST /events/{event_id}/tokens/{token_id}/revoke``: sign that computer out (revoke the
  builder token; the gateway refuses it within its 10-second cache). Pausing the builder's AI
  access is E06.S4's ``POST /api/events/{id}/teams/{team}/members/{user}/suspend``.

Event managers of the event and admins only (403 otherwise; 404 for an unknown event).
Answers are ``no-store``. Errors: 422 ``invalid_webhook`` (plain words, never echoing the
URL), 503 ``credential_store_unavailable``, 502 ``webhook_failed`` on a failed test (one
generic message: the cause is logged, never shown).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select

from pathcreators.alerts.channel import WebhookUrlError, channel_of, remove_webhook, set_webhook
from pathcreators.alerts.delivery import send_test_chat
from pathcreators.alerts.schemas import (
    EventAlertsOut,
    RevokeOut,
    WebhookIn,
    WebhookOut,
    WebhookTestOut,
)
from pathcreators.alerts.service import event_alerts
from pathcreators.alerts.subscribers import webhook_sender
from pathcreators.alerts.webhook_net import WebhookError
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.users.roles import Role
from pathcreators.gateway.access import revocations
from pathcreators.security.auth.dependencies import Db, problem, require_event_role
from pathcreators.security.auth.roles import Principal
from pathcreators.security.auth.settings import AuthSettings
from pathcreators.security.credentials import CredentialSettings, CredentialStore, MasterKeyError
from pathcreators.security.device.models import BuilderToken, RevokedReason
from pathcreators.security.device.service import revoke_token
from pathcreators.settings import Settings, get_settings

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

EventManager = Annotated[Principal, Depends(require_event_role(Role.EVENT_MANAGER))]


def utcnow() -> datetime:
    return datetime.now(UTC)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


async def _event(db: Db, event_id: uuid.UUID) -> Event:
    event = await db.get(Event, event_id)
    if event is None:
        raise problem(404, "not_found", "We can't find that event.")
    return event


def get_store() -> CredentialStore:
    try:
        return CredentialStore(get_settings(CredentialSettings).keyring())
    except MasterKeyError as error:
        log.error("alerts.credentials_unavailable", reason=str(error))
        raise problem(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "credential_store_unavailable",
            "Chat webhooks can't be stored on this server yet (its credential store isn't set "
            "up). Alerts still go out by email. Ask the platform team.",
        ) from None


Store = Annotated[CredentialStore, Depends(get_store)]


@router.get(
    "/events/{event_id}",
    summary="The event's alerts, misused sign-ins and chat webhook status (event managers)",
    response_model=EventAlertsOut,
    responses={
        403: {"description": "Not a manager of this event"},
        404: {"description": "No such event"},
    },
)
async def read_alerts(
    event_id: uuid.UUID, user: EventManager, db: Db, response: Response
) -> EventAlertsOut:
    _no_store(response)
    return await event_alerts(db, await _event(db, event_id), now=utcnow())


@router.put(
    "/events/{event_id}/webhook",
    summary="Set or replace the event's chat webhook (write-only)",
    response_model=WebhookOut,
)
async def put_webhook(
    event_id: uuid.UUID, body: WebhookIn, user: EventManager, db: Db, store: Store,
    response: Response,
) -> WebhookOut:  # fmt: skip
    _no_store(response)
    await _event(db, event_id)
    try:
        channel = await set_webhook(
            db,
            store,
            event_id=event_id,
            url=body.url.get_secret_value(),
            environment=get_settings(Settings).environment,
            actor_id=user.user_id,
            now=utcnow(),
        )
    except WebhookUrlError as error:
        raise problem(422, "invalid_webhook", str(error)) from None
    await db.commit()
    return WebhookOut(configured=True, set_at=channel.webhook_set_at)


@router.delete(
    "/events/{event_id}/webhook",
    summary="Stop posting the event's alerts to chat",
    response_model=WebhookOut,
)
async def delete_webhook(
    event_id: uuid.UUID, user: EventManager, db: Db, response: Response
) -> WebhookOut:
    _no_store(response)
    await _event(db, event_id)
    await remove_webhook(db, event_id=event_id, actor_id=user.user_id)
    await db.commit()
    return WebhookOut(configured=False, set_at=None)


@router.post(
    "/events/{event_id}/webhook/test",
    summary="Post a test message to the event's chat webhook",
    response_model=WebhookTestOut,
    responses={502: {"description": "The chat tool refused or couldn't be reached"}},
)
async def post_test_message(
    event_id: uuid.UUID, user: EventManager, db: Db, store: Store, response: Response
) -> WebhookTestOut:
    _no_store(response)
    event = await _event(db, event_id)
    channel = await channel_of(db, event_id)
    if channel is None or channel.webhook_credential_id is None:
        return WebhookTestOut(sent=False)
    try:
        sent = await send_test_chat(
            db,
            event,
            store=store,
            sender=webhook_sender(),
            public_base_url=get_settings(AuthSettings).auth_public_base_url,
        )
    except WebhookError as error:
        log.warning("alerts.webhook_test_failed", error=str(error))
        raise problem(
            502,
            "webhook_failed",
            "The test message didn't get through. Check the webhook address in your chat tool, "
            "or set it again.",
        ) from None
    return WebhookTestOut(sent=sent)


@router.post(
    "/events/{event_id}/tokens/{token_id}/revoke",
    summary="Sign out one builder sign-in (revoke its builder token)",
    response_model=RevokeOut,
)
async def revoke(
    event_id: uuid.UUID, token_id: uuid.UUID, user: EventManager, db: Db, response: Response
) -> RevokeOut:
    _no_store(response)
    await _event(db, event_id)
    token = (
        await db.execute(
            select(BuilderToken)
            .where(BuilderToken.id == token_id, BuilderToken.event_id == event_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None:
        raise problem(404, "not_found", "We can't find that sign-in for this event.")
    changed = token.revoked_at is None
    await revoke_token(
        db, token, reason=RevokedReason.ADMIN, now=utcnow(), actor=audit.Actor.user(user.user_id)
    )
    await db.commit()
    await revocations.announce(db)  # every gateway replica drops it now, not in 45 s
    return RevokeOut(signed_out=True, changed=changed)
