"""A paced mock of the Anthropic Messages API for the gateway load test (E14.S2).

It never calls a model. Each streamed answer follows the real event sequence
(``message_start``, ``ping``, ``content_block_start``, ``content_block_delta``…,
``content_block_stop``, ``message_delta`` with usage, ``message_stop``) at a realistic pace,
so the gateway does the same work per chunk as with the real API.

The k6 script steers each answer through ``metadata.user_id`` (a real API field the gateway
forwards untouched), e.g. ``lt:out=600:ttft=800:chunk=40``:

* ``out``   output tokens (3 per ``content_block_delta``, like Sonnet's typical chunks);
* ``ttft``  milliseconds before ``message_start`` (prefill / queueing at the provider);
* ``chunk`` milliseconds between deltas (40 ms x 3 tokens = 75 tokens/s).

A long answer is just a slow one: ``out=900:chunk=1000`` streams for five minutes. Like the
real API, the mock sends a ``ping`` event every ``PING_SECONDS`` while an answer runs.

Every delta's text starts with ``<t=MICROS>``, the mock's wall clock when it sent the delta.
The pods share one host clock on the k3d stand-in, so k6 subtracts it from its own receive
time: the one-way delay per chunk, direct and through the gateway, from the same clock.

``POST /_fault`` (``{"mode": "error529" | "drop" | "overloaded" | "ok", "seconds": 30}``) makes
the mock fail for a while, to watch the gateway fail over to the other upstream under load.

Run: ``uvicorn mock_upstream:app --workers 4 --ssl-keyfile … --ssl-certfile …``. The API key
it accepts is read from the file ``$MOCK_API_KEY_FILE`` (generated per run, never committed).
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

KEY = Path(os.environ.get("MOCK_API_KEY_FILE", "/run/mock/api_key")).read_text().strip()
NAME = os.environ.get("MOCK_NAME", "mock")
FAULT_FILE = Path(os.environ.get("MOCK_FAULT_FILE", "/tmp/mock-fault"))  # noqa: S108
"""Shared by the uvicorn workers: ``<mode> <until epoch seconds>``."""
_fault = {"checked": 0.0, "mode": "ok"}
PING_SECONDS = 10.0
LIMITED = "-limited"
WORDS = ("the", "gateway", "streams", "each", "token", "as", "soon", "as", "it", "arrives")


def sse(event: str, data: dict[str, object]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


def shape(body: dict[str, object]) -> tuple[int, float, float]:
    out, ttft, chunk = 300, 0.6, 0.04
    meta = body.get("metadata")
    tag = meta.get("user_id", "") if isinstance(meta, dict) else ""
    if isinstance(tag, str) and tag.startswith("lt:"):
        for part in tag[3:].split(":"):
            key, _, value = part.partition("=")
            if key == "out" and value.isdigit():
                out = min(int(value), 32_000)
            elif key == "ttft" and value.isdigit():
                ttft = int(value) / 1000
            elif key == "chunk" and value.isdigit():
                chunk = int(value) / 1000
    return out, ttft, chunk


def fault() -> str:
    """The current fault mode, re-read at most twice a second (one stat per worker)."""
    now = time.monotonic()
    if now - float(_fault["checked"]) > 0.5:
        _fault["checked"] = now
        try:
            mode, until = FAULT_FILE.read_text().split()
            _fault["mode"] = mode if time.time() < float(until) else "ok"
        except (OSError, ValueError):
            _fault["mode"] = "ok"
    return str(_fault["mode"])


def authorized(request: Request) -> bool:
    return request.headers.get("x-api-key", "") in (KEY, KEY + LIMITED)


def limited(request: Request) -> bool:
    """The key with ``-limited`` appended answers like a gateway quota refusal (429): lets a
    local smoke run of the k6 script, aimed straight at a mock, prove its quota gates."""
    return request.headers.get("x-api-key", "") == KEY + LIMITED


def error(status: int, kind: str) -> JSONResponse:
    return JSONResponse(
        {"type": "error", "error": {"type": kind, "message": f"{NAME}: {kind}"}}, status
    )


async def count_tokens(request: Request) -> Response:
    if not authorized(request):
        return error(401, "authentication_error")
    raw = await request.body()
    return JSONResponse({"input_tokens": max(1, len(raw) // 4)})


async def answer(
    model: str, inputs: int, out: int, ttft: float, gap: float
) -> AsyncIterator[bytes]:
    await asyncio.sleep(ttft)
    msg = {
        "id": f"msg_{uuid.uuid4().hex[:24]}", "type": "message", "role": "assistant",
        "model": model, "content": [], "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": inputs, "output_tokens": 1,
                  "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
    }  # fmt: skip
    yield sse("message_start", {"type": "message_start", "message": msg})
    yield sse("ping", {"type": "ping"})
    yield sse(
        "content_block_start",
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    )
    sent = 0
    rng = random.Random()  # noqa: S311 - filler words, not security
    next_at = time.monotonic()
    ping_at = next_at + PING_SECONDS
    while sent < out:
        next_at += gap
        while ping_at < next_at:  # pings while a slow answer runs
            delay = ping_at - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            yield sse("ping", {"type": "ping"})
            ping_at += PING_SECONDS
        delay = next_at - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        if fault() == "drop":
            return  # cut mid-stream: no message_stop (the gateway must notice)
        if fault() == "overloaded":  # the API's own mid-stream error event
            yield sse(
                "error", {"type": "error", "error": {"type": "overloaded_error", "message": "mock"}}
            )
            return  # fmt: skip
        words = " ".join(rng.choice(WORDS) for _ in range(3))
        text = f"<t={time.time_ns() // 1000}> {words} "
        yield sse(
            "content_block_delta",
            {"type": "content_block_delta", "index": 0,
             "delta": {"type": "text_delta", "text": text}},
        )  # fmt: skip
        sent += 3
    yield sse("content_block_stop", {"type": "content_block_stop", "index": 0})
    yield sse(
        "message_delta",
        {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
         "usage": {"output_tokens": sent}},
    )  # fmt: skip
    yield sse("message_stop", {"type": "message_stop"})


async def messages(request: Request) -> Response:
    if not authorized(request):
        return error(401, "authentication_error")
    if fault() == "error529":
        return error(529, "overloaded_error")
    if limited(request):
        return error(429, "rate_limit_error")
    raw = await request.body()
    body = json.loads(raw)
    out, ttft, gap = shape(body)
    model = str(body.get("model") or "claude-sonnet-4-5")
    inputs = max(1, len(raw) // 4)
    if not body.get("stream"):
        await asyncio.sleep(ttft + gap * out / 3)
        message = {
            "id": f"msg_{uuid.uuid4().hex[:24]}", "type": "message", "role": "assistant",
            "model": model, "content": [{"type": "text", "text": "ok"}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": inputs, "output_tokens": out},
        }  # fmt: skip
        return JSONResponse(message)
    return StreamingResponse(
        answer(model, inputs, out, ttft, gap),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache", "request-id": f"req_{uuid.uuid4().hex[:20]}"},
    )


async def set_fault(request: Request) -> Response:
    data = await request.json()
    mode = str(data.get("mode", "ok"))
    if mode not in ("ok", "error529", "drop", "overloaded"):
        return error(400, "invalid_request_error")
    until = time.time() + float(data.get("seconds", 30))
    await asyncio.to_thread(FAULT_FILE.write_text, f"{mode} {until}")
    return JSONResponse({"name": NAME, "mode": mode, "until": until})


async def healthz(request: Request) -> Response:
    return JSONResponse({"status": "ok", "name": NAME, "fault": fault()})


app = Starlette(
    routes=[
        Route("/v1/messages", messages, methods=["POST"]),
        Route("/v1/messages/count_tokens", count_tokens, methods=["POST"]),
        Route("/_fault", set_fault, methods=["POST"]),
        Route("/healthz", healthz),
    ]
)
