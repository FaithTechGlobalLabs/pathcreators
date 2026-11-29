"""Webhook receiver: a FastAPI router the API service mounts at ``/github/webhook``.

It verifies the signature on the raw body, drops redeliveries (``X-GitHub-Delivery`` is
the same GUID on a redelivery), parses the event and hands it to a sink, then answers 202.
The GUID is recorded only after the sink succeeded (in E07: in the same transaction as the
event row), so a delivery that failed with 500 is processed when GitHub redelivers it.
GitHub waits at most 10 seconds and does not retry on its own, so the sink must only
record the event (in E07: insert a row / enqueue a job), never call GitHub.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

from pc_github.webhooks import (
    BadPayloadError,
    BadSignatureError,
    Event,
    parse_event,
    verify_signature,
)

Sink = Callable[[str, Event], None]


class DeliveryLog:
    """Remembers recent delivery ids. In E07 this is a unique constraint on the events table."""

    def __init__(self, size: int = 10_000) -> None:
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._size = size

    def seen(self, guid: str) -> bool:
        return guid in self._seen

    def record(self, guid: str) -> None:
        self._seen[guid] = None
        if len(self._seen) > self._size:
            self._seen.popitem(last=False)


def webhook_router(secret: str, sink: Sink, *, deliveries: DeliveryLog | None = None) -> APIRouter:
    router = APIRouter()
    seen = deliveries or DeliveryLog()

    @router.post("/github/webhook")
    async def receive(request: Request) -> JSONResponse:
        body = await request.body()
        try:
            verify_signature(secret, body, request.headers.get("x-hub-signature-256"))
        except BadSignatureError:
            return JSONResponse({"detail": "invalid signature"}, status_code=401)
        guid = request.headers.get("x-github-delivery", "")
        event_name = request.headers.get("x-github-event", "")
        if not guid:
            return JSONResponse({"detail": "missing X-GitHub-Delivery"}, status_code=400)
        if seen.seen(guid):
            return JSONResponse({"detail": "duplicate delivery ignored"}, status_code=202)
        try:
            event = parse_event(event_name, body)
        except BadPayloadError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        if event is None:
            seen.record(guid)
            return JSONResponse({"detail": f"{event_name} ignored"}, status_code=202)
        try:
            sink(guid, event)
        except Exception:
            return JSONResponse({"detail": "not recorded, redeliver"}, status_code=500)
        seen.record(guid)
        return JSONResponse({"detail": "accepted"}, status_code=202)

    return router


def demo_app(secret: str) -> tuple[FastAPI, list[dict]]:
    """A stand-alone receiver for the scripted demo: records events, lists them at GET /events."""
    events: list[dict] = []
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(
        webhook_router(
            secret,
            lambda guid, e: events.append(
                {"delivery": guid, "type": type(e).__name__, **asdict(e)}
            ),
        )
    )

    @app.get("/events")
    async def list_events() -> list[dict]:
        return events

    return app, events
