"""A fake Anthropic Messages API upstream (promoted from the E02.S1 spike's mock).

No model, no network: it plays the scripts in ``scenario.py`` (``MOCK:WRITE``, ``MOCK:BASH``,
``MOCK:BUILD``, ``MOCK:LONG``), one step per request, so the real Claude Code CLI really runs
the tools it asks for. It speaks the wire format Claude Code expects: ``POST /v1/messages``
(SSE with ``ping`` events, or JSON) and ``POST /v1/messages/count_tokens``.

Failure modes for tests (``state.mode``): ``error500``, ``error429``, ``overloaded``,
``notfound404``, ``end_without_stop`` (closes the stream with no ``message_stop``) and
``bad_key``. ``state.gzip`` = ``when_accepted`` / ``always`` compresses like real servers.

Every request is recorded (``state.requests``, and a JSONL log when run as a process) with
credential headers as short SHA-256 fingerprints only, so a test can tell *which* key arrived
without the log ever holding one.

Run as a process (the Claude Code CLI test)::

    python -m tests.gateway.fakes.anthropic_upstream --port 59211 --key-file KEYFILE --log LOG
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import time
import uuid
import zlib
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from pathcreators.gateway.providers.sse import sse_event
from tests.gateway.fakes.scenario import Conversation, Step, next_step


def fingerprint(value: str | None) -> str | None:
    return hashlib.sha256(value.encode()).hexdigest()[:16] if value else None


def _tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(b.get("text", ""))
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def conversation_from_messages(body: dict[str, Any]) -> Conversation:
    conv = Conversation()
    conv.tool_names = {t.get("name", "") for t in body.get("tools", []) or []}
    prev_user_text = False
    for msg in body.get("messages", []):
        content = msg.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        texts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
        if msg.get("role") != "user":
            prev_user_text = False
            continue
        n_results = sum(1 for b in blocks if b.get("type") == "tool_result")
        for block in blocks:
            if block.get("type") == "tool_result":
                conv.last_tool_result = _tool_result_text(block.get("content"))
        if not n_results and any("cut off mid-stream" in t for t in texts):
            prev_user_text = False  # Claude Code's resume prompt: same turn, replay the step
            continue
        if n_results:
            conv.tool_results_after_last_text += n_results
        elif prev_user_text and conv.user_texts:
            conv.user_texts[-1] += "\n" + "\n".join(texts)
        else:
            conv.user_texts.append("\n".join(texts))
            conv.tool_results_after_last_text = 0
        prev_user_text = not n_results
    return conv


@dataclass
class FakeState:
    name: str
    key: str | None
    log: Path | None = None
    chunk_delay: float = 0.0
    mode: str = "ok"
    gzip: str = "off"
    requests: list[dict[str, Any]] = field(default_factory=list)
    bodies: list[bytes] = field(default_factory=list)

    @property
    def last(self) -> dict[str, Any]:
        return self.requests[-1]

    def record(self, entry: dict[str, Any], raw: bytes) -> None:
        self.requests.append(entry)
        self.bodies.append(raw)
        if self.log:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("a") as fh:
                fh.write(json.dumps(entry) + "\n")


def _err(status: int, kind: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"type": "error", "error": {"type": kind, "message": message}}, status_code=status
    )


def _seen(request: Request) -> dict[str, Any]:
    auth = request.headers.get("authorization")
    return {
        "path": request.url.path,
        "query": request.url.query,
        "x_api_key_sha256": fingerprint(request.headers.get("x-api-key")),
        "authorization_present": auth is not None,
        "headers": {
            k: v
            for k, v in request.headers.items()
            if k.startswith(("anthropic-", "x-claude-code-"))
            or k in ("accept-encoding", "content-type", "cookie", "x-unrelated")
        },
    }


def create_app(
    name: str = "fake", key: str | None = None, log: Path | None = None, chunk_delay: float = 0.0
) -> FastAPI:
    app = FastAPI()
    state = FakeState(name=name, key=key, log=log, chunk_delay=chunk_delay)
    app.state.fake = state

    def key_ok(request: Request) -> bool:
        return state.key is None or request.headers.get("x-api-key") == state.key

    @app.post("/v1/messages/count_tokens")
    async def count_tokens(request: Request) -> Response:
        raw = await request.body()
        state.record({"ts": time.time(), "upstream": state.name, **_seen(request)}, raw)
        if not key_ok(request):
            return _err(401, "authentication_error", "fake: invalid x-api-key")
        return JSONResponse({"input_tokens": max(1, len(raw) // 4)})

    @app.post("/v1/messages")
    async def messages(request: Request) -> Response:
        raw = await request.body()
        body = json.loads(raw)
        step = next_step(conversation_from_messages(body))
        state.record(
            {
                "ts": time.time(),
                "upstream": state.name,
                "model": body.get("model"),
                "stream": bool(body.get("stream")),
                "n_messages": len(body.get("messages", [])),
                "reply_tool": step.tool.name if step.tool else None,
                "tools": sorted(t.get("name", "") for t in body.get("tools", []) or []),
                **_seen(request),
            },
            raw,
        )
        if not key_ok(request) or state.mode == "bad_key":
            return _err(401, "authentication_error", "fake: invalid x-api-key")
        if state.mode == "error500":
            return _err(500, "api_error", f"fake {state.name}: injected 500")
        if state.mode == "error429":
            return _err(429, "rate_limit_error", f"fake {state.name}: injected 429")
        if state.mode == "overloaded":
            return _err(529, "overloaded_error", f"fake {state.name}: injected overload")
        if state.mode == "notfound404":
            return _err(404, "not_found_error", f"model: {body.get('model')}")
        msg_id = f"msg_fake_{uuid.uuid4().hex[:16]}"
        model = str(body.get("model", "fake-model"))
        accepts_gzip = "gzip" in request.headers.get("accept-encoding", "")
        compress = state.gzip == "always" or (state.gzip == "when_accepted" and accepts_gzip)
        if body.get("stream"):
            stream = stream_step(state, msg_id, model, step)
            if compress:
                return StreamingResponse(
                    _gzip_stream(stream),
                    media_type="text/event-stream",
                    headers={"content-encoding": "gzip"},
                )
            return StreamingResponse(
                stream, media_type="text/event-stream", headers={"request-id": msg_id}
            )
        full = json.dumps(full_message(msg_id, model, step)).encode()
        if compress:
            return Response(
                gzip.compress(full),
                media_type="application/json",
                headers={"content-encoding": "gzip"},
            )
        return Response(full, media_type="application/json", headers={"request-id": msg_id})

    return app


async def _gzip_stream(stream: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    z = zlib.compressobj(wbits=31)
    async for chunk in stream:
        yield z.compress(chunk) + z.flush(zlib.Z_SYNC_FLUSH)
    yield z.flush()


def full_message(msg_id: str, model: str, step: Step) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if step.text:
        content.append({"type": "text", "text": step.text})
    if step.tool:
        content.append(
            {
                "type": "tool_use",
                "id": f"toolu_{uuid.uuid4().hex[:20]}",
                "name": step.tool.name,
                "input": step.tool.input,
            }
        )
    return {
        "id": msg_id,
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": "tool_use" if step.tool else "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 20},
    }


def _chunks(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


async def stream_step(
    state: FakeState, msg_id: str, model: str, step: Step
) -> AsyncIterator[bytes]:
    start = {
        "type": "message_start",
        "message": {
            "id": msg_id,
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 100,
                "output_tokens": 1,
                "cache_creation_input_tokens": 7,
                "cache_read_input_tokens": 3,
            },
        },
    }
    yield sse_event("message_start", start)
    yield sse_event("ping", {"type": "ping"})
    index, out_tokens = 0, 0
    if step.text:
        yield sse_event(
            "content_block_start",
            {
                "type": "content_block_start",
                "index": index,
                "content_block": {"type": "text", "text": ""},
            },
        )
        for n, piece in enumerate(_chunks(step.text, 12)):
            if state.chunk_delay:
                await asyncio.sleep(state.chunk_delay)
            if n % 4 == 3:
                yield sse_event("ping", {"type": "ping"})
            delta = {"type": "text_delta", "text": piece}
            yield sse_event(
                "content_block_delta",
                {"type": "content_block_delta", "index": index, "delta": delta},
            )
            out_tokens += 3
        yield sse_event("content_block_stop", {"type": "content_block_stop", "index": index})
        index += 1
    if step.tool:
        block = {
            "type": "tool_use",
            "id": f"toolu_{uuid.uuid4().hex[:20]}",
            "name": step.tool.name,
            "input": {},
        }
        yield sse_event(
            "content_block_start",
            {"type": "content_block_start", "index": index, "content_block": block},
        )
        for piece in _chunks(json.dumps(step.tool.input), 24):
            delta = {"type": "input_json_delta", "partial_json": piece}
            yield sse_event(
                "content_block_delta",
                {"type": "content_block_delta", "index": index, "delta": delta},
            )
            out_tokens += 6
        yield sse_event("content_block_stop", {"type": "content_block_stop", "index": index})
    if state.mode == "end_without_stop":
        return
    stop = "tool_use" if step.tool else "end_turn"
    yield sse_event(
        "message_delta",
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop, "stop_sequence": None},
            "usage": {"output_tokens": max(out_tokens, 1)},
        },
    )
    yield sse_event("message_stop", {"type": "message_stop"})


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--name", default="fake")
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--chunk-delay", type=float, default=0.0)
    args = parser.parse_args()
    key = args.key_file.read_text().strip()
    app = create_app(args.name, key, args.log, args.chunk_delay)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
