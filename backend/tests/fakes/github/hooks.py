"""Webhook signing and delivery, as GitHub does it for a GitHub App.

GitHub POSTs the JSON payload to the App's webhook URL with:

- ``X-GitHub-Event``: the event name (``member``, ``organization``, ...)
- ``X-GitHub-Delivery``: a GUID per delivery (redeliveries reuse it)
- ``X-GitHub-Hook-ID``, ``X-GitHub-Hook-Installation-Target-Type: integration``,
  ``X-GitHub-Hook-Installation-Target-ID: <app id>``
- ``X-Hub-Signature-256: sha256=<hex HMAC-SHA256 of the raw body, keyed with the webhook secret>``
  (and the legacy SHA-1 ``X-Hub-Signature``)
- ``User-Agent: GitHub-Hookshot/<id>``

GitHub gives the receiver 10 seconds to answer and does not retry failed deliveries on its
own (they can be redelivered from the UI/API), so receivers must answer fast and the
platform must have a polling fallback.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from tests.fakes.github.state import now

DELIVERY_TIMEOUT_SECONDS = 10.0


def sign_sha256(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def sign_sha1(secret: str, body: bytes) -> str:
    return "sha1=" + hmac.new(secret.encode(), body, hashlib.sha1).hexdigest()


@dataclass
class Delivery:
    guid: str
    event: str
    action: str | None
    payload: dict[str, Any]
    body: bytes
    headers: dict[str, str]
    status_code: int | None = None
    error: str | None = None
    delivered_at: datetime = field(default_factory=now)

    def summary(self) -> dict[str, Any]:
        return {
            "guid": self.guid,
            "event": self.event,
            "action": self.action,
            "status_code": self.status_code,
            "error": self.error,
            "delivered_at": self.delivered_at.isoformat(),
        }


class WebhookSender:
    def __init__(
        self, *, url: str | None, secret: str | None, app_id: int, hook_id: int = 424242
    ) -> None:
        self.url = url
        self.secret = secret
        self.app_id = app_id
        self.hook_id = hook_id
        self.deliveries: list[Delivery] = []

    def build(self, event: str, payload: dict[str, Any], guid: str | None = None) -> Delivery:
        body = json.dumps(payload, separators=(",", ":")).encode()
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "GitHub-Hookshot/fake",
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": guid or str(uuid.uuid4()),
            "X-GitHub-Hook-ID": str(self.hook_id),
            "X-GitHub-Hook-Installation-Target-Type": "integration",
            "X-GitHub-Hook-Installation-Target-ID": str(self.app_id),
        }
        if self.secret:
            headers["X-Hub-Signature"] = sign_sha1(self.secret, body)
            headers["X-Hub-Signature-256"] = sign_sha256(self.secret, body)
        return Delivery(
            headers["X-GitHub-Delivery"], event, payload.get("action"), payload, body, headers
        )

    async def send(self, event: str, payload: dict[str, Any]) -> Delivery:
        delivery = self.build(event, payload)
        self.deliveries.append(delivery)
        await self._post(delivery)
        return delivery

    async def redeliver(self, guid: str) -> Delivery:
        original = next(d for d in self.deliveries if d.guid == guid)
        again = Delivery(
            original.guid,
            original.event,
            original.action,
            original.payload,
            original.body,
            dict(original.headers),
        )
        self.deliveries.append(again)
        await self._post(again)
        return again

    async def _post(self, delivery: Delivery) -> None:
        if not self.url:
            delivery.error = "no webhook URL configured"
            return
        try:
            async with httpx.AsyncClient(timeout=DELIVERY_TIMEOUT_SECONDS) as client:
                resp = await client.post(self.url, content=delivery.body, headers=delivery.headers)
            delivery.status_code = resp.status_code
        except httpx.HTTPError as exc:
            delivery.error = type(exc).__name__
