"""/api/github/webhook: the GitHub App's webhook receiver (ADR-004 "Webhooks", GIT-05).

0. Bodies over 1 MB get 413: refused on ``Content-Length`` first, otherwise while streaming,
   without buffering them.
1. The ``X-Hub-Signature-256`` HMAC-SHA256 of the **raw body** is checked against
   ``github_webhook_secret`` in constant time, before anything is parsed. A missing, malformed
   or wrong signature gets 401. Without a configured secret every delivery gets 503.
2. A delivery GUID (``X-GitHub-Delivery``) already processed gets 202 and nothing happens.
3. ``member`` and ``organization`` events are validated against GitHub's schema (400 if they
   don't match) and applied (``team_repos.webhooks``); other events are recorded and ignored.
4. The GUID is recorded in the same transaction as the change, so a delivery that failed (500)
   is processed when GitHub delivers it again. Answers 202 at once; GitHub is never called.

No session, no CSRF: GitHub is the caller, and the signature is the authentication. Not in the
OpenAPI document (it isn't for the web app).
"""

from __future__ import annotations

import json
import re

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from pathcreators.db.session import get_database
from pathcreators.integrations.github import GitHubSettings
from pathcreators.integrations.github.webhooks import (
    DELIVERY_HEADER,
    EVENT_HEADER,
    SIGNATURE_HEADER,
    BadPayloadError,
    BadSignatureError,
    parse_event,
    verify_signature,
)
from pathcreators.settings import get_settings
from pathcreators.team_repos.webhooks import already_handled, handle_delivery

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/github", tags=["github"], include_in_schema=False)

MAX_BODY_BYTES = 1_000_000  # GitHub caps payloads at 25 MB; ours are a few KB
_GUID = re.compile(r"[0-9A-Za-z-]{1,64}")
_EVENT = re.compile(r"[a-z_]{1,40}")


def _answer(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


@router.post("/webhook")
async def receive(request: Request) -> JSONResponse:
    secret = get_settings(GitHubSettings).github_webhook_secret
    if secret is None or not secret.get_secret_value():
        log.error("github.webhook_not_configured")
        return _answer(503, "webhook secret not configured")
    body = await _read_capped(request)
    if body is None:
        return _answer(413, "payload too large")
    try:
        verify_signature(secret.get_secret_value(), body, request.headers.get(SIGNATURE_HEADER))
    except BadSignatureError as exc:
        log.warning("github.webhook_bad_signature", reason=str(exc))
        return _answer(401, "invalid signature")
    guid = request.headers.get(DELIVERY_HEADER, "")
    event_name = request.headers.get(EVENT_HEADER, "")
    if not _GUID.fullmatch(guid) or not _EVENT.fullmatch(event_name):
        return _answer(400, "missing or malformed X-GitHub-Delivery or X-GitHub-Event")
    database = get_database(request)
    async with database.session() as session:
        if await already_handled(session, guid):
            return _answer(202, "duplicate delivery ignored")
        try:
            event = parse_event(event_name, body)
        except BadPayloadError as exc:
            log.warning("github.webhook_bad_payload", github_event=event_name)
            return _answer(400, str(exc))
        action = _action(body)
        try:
            handled = await handle_delivery(
                session, guid=guid, event_name=event_name, action=action, event=event
            )
        except Exception:
            log.exception("github.webhook_failed", github_event=event_name, delivery=guid)
            await session.rollback()
            return _answer(500, "not recorded; redeliver")
    log.info(
        "github.webhook",
        github_event=event_name,
        action=action,
        delivery=guid,
        duplicate=not handled,
    )
    return _answer(202, "accepted" if handled else "duplicate delivery ignored")


async def _read_capped(request: Request) -> bytes | None:
    """The raw body, or None if it is over ``MAX_BODY_BYTES``: refused on ``Content-Length``
    before reading anything, otherwise read in chunks and abandoned as soon as it passes the
    cap, so an oversized body is never buffered."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_BODY_BYTES:
                return None
        except ValueError:
            return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _action(body: bytes) -> str | None:
    try:
        value = json.loads(body).get("action")
    except (ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


__all__ = ["router"]
