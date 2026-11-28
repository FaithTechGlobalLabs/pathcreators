"""Mock Anthropic Messages API upstream (no real model, no network).

Speaks the wire format Claude Code expects: POST /v1/messages (SSE streaming
and non-streaming), POST /v1/messages/count_tokens. It plays the scripts in
`scenario.py`, emits `ping` events and can stream slowly to simulate long
generations. Every request is appended to a JSONL request log, which is the
evidence that Claude Code's model traffic reached this mock and nothing else.

Run:  python -m mocks.anthropic_mock --port 58611 --name primary \
          --key-file /tmp/.../secrets/mock_key_primary --log /tmp/.../primary.jsonl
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
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from gateway.sse import sse_event
from mocks.scenario import Conversation, Step, next_step


def conversation_from_messages(body: dict[str, Any]) -> Conversation:
    conv = Conversation()
    all_text: list[str] = []
    system = body.get("system", "")
    if isinstance(system, list):
        system = "\n".join(b.get("text", "") for b in system if isinstance(b, dict))
    all_text.append(system)
    conv.tool_names = {t.get("name", "") for t in body.get("tools", []) or []}
    prev_user_text = False
    for msg in body.get("messages", []):
        content = msg.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
        texts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
        all_text.extend(texts)
        if msg.get("role") != "user":
            prev_user_text = msg.get("role") == "system" and prev_user_text
            continue
        n_results = sum(1 for b in blocks if b.get("type") == "tool_result")
        if not n_results and any("cut off mid-stream" in t for t in texts):
            # Claude Code's own resume prompt after a dropped stream: same turn, replay the step
            prev_user_text = False
            continue
        if n_results:
            conv.tool_results_after_last_text += n_results
        elif prev_user_text and conv.user_texts:  # consecutive user turns form one turn
            conv.user_texts[-1] += "\n" + "\n".join(texts)
        else:
            conv.user_texts.append("\n".join(texts))
            conv.tool_results_after_last_text = 0
        prev_user_text = not n_results
    conv.system_text = "\n".join(all_text)
    return conv


def fingerprint(value: str | None) -> str | None:
    """Short SHA-256 of a credential header, so the log can show WHICH credential
    arrived without ever containing it."""
    return hashlib.sha256(value.encode()).hexdigest()[:16] if value else None


def auth_seen(request: Request) -> dict[str, Any]:
    auth = request.headers.get("authorization")
    return {
        "x_api_key_sha256": fingerprint(request.headers.get("x-api-key")),
        "authorization_present": auth is not None,
        "authorization_sha256": fingerprint(auth[7:] if auth and auth.lower().startswith("bearer ") else auth),
    }


def forwarded_headers(request: Request) -> dict[str, str]:
    """The non-secret headers a gateway is expected to pass through."""
    return {k: v for k, v in request.headers.items() if k.startswith(("anthropic-", "x-claude-code-")) or k in ("user-agent", "accept-encoding")}


def _chunks(text: str, size: int = 12) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


class MockState:
    def __init__(self, name: str, key_file: Path | None, log: Path | None, chunk_delay: float) -> None:
        self.name = name
        self.key_file = key_file
        self.log = log
        self.chunk_delay = chunk_delay
        self.mode = "ok"  # ok | error500 | error429 | overloaded | notfound404 | drop_mid_stream | end_without_stop
        # off | when_accepted (gzip if the client sends Accept-Encoding: gzip, like real
        # servers) | always (gzip even when the client asked for identity)
        self.gzip = "off"
        self.requests = 0
        self.last: dict[str, Any] = {}

    def expected_key(self) -> str | None:
        if self.key_file is None:
            return None
        return self.key_file.read_text().strip()

    def record(self, entry: dict[str, Any]) -> None:
        self.requests += 1
        self.last = entry
        if self.log:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("a") as fh:
                fh.write(json.dumps(entry) + "\n")


def _err(status: int, etype: str, message: str) -> JSONResponse:
    return JSONResponse({"type": "error", "error": {"type": etype, "message": message}}, status_code=status)


def create_app(name: str = "mock", key_file: Path | None = None, log: Path | None = None, chunk_delay: float = 0.0) -> FastAPI:
    app = FastAPI()
    st = MockState(name, key_file, log, chunk_delay)
    app.state.mock = st

    def auth_ok(request: Request) -> bool:
        want = st.expected_key()
        return want is None or request.headers.get("x-api-key") == want

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "name": st.name, "mode": st.mode, "requests": st.requests}

    @app.post("/admin/mode")
    async def set_mode(request: Request) -> dict[str, str]:
        st.mode = (await request.json())["mode"]
        return {"mode": st.mode}

    @app.post("/v1/messages/count_tokens")
    async def count_tokens(request: Request) -> JSONResponse:
        body = await request.json()
        st.record({"ts": time.time(), "upstream": st.name, "path": "/v1/messages/count_tokens", "query": request.url.query, "model": body.get("model"),
                   "auth": auth_seen(request)})
        if not auth_ok(request):
            return _err(401, "authentication_error", "mock: invalid x-api-key")
        return JSONResponse({"input_tokens": max(1, len(json.dumps(body)) // 4)})

    @app.post("/v1/messages")
    async def messages(request: Request):  # noqa: ANN202
        body = await request.json()
        conv = conversation_from_messages(body)
        step = next_step(conv)
        st.record(
            {
                "ts": time.time(),
                "upstream": st.name,
                "path": "/v1/messages",
                "query": request.url.query,
                "model": body.get("model"),
                "stream": bool(body.get("stream")),
                "n_messages": len(body.get("messages", [])),
                "tools": sorted(conv.tool_names),
                "headers": forwarded_headers(request),
                "auth": auth_seen(request),
                "latest_user_text": (conv.user_texts[-1] if conv.user_texts else "")[-300:],
                "system_and_context_text": conv.system_text,
                "reply": {"text": step.text, "tool": step.tool.name if step.tool else None},
            }
        )
        if not auth_ok(request):
            return _err(401, "authentication_error", "mock: invalid x-api-key")
        if st.mode == "error500":
            return _err(500, "api_error", f"mock {st.name}: injected 500")
        if st.mode == "error429":
            return _err(429, "rate_limit_error", f"mock {st.name}: injected 429")
        if st.mode == "overloaded":
            return _err(529, "overloaded_error", f"mock {st.name}: injected overload")
        if st.mode == "notfound404":
            return _err(404, "not_found_error", f"model: {body.get('model')}")
        msg_id = f"msg_mock_{uuid.uuid4().hex[:16]}"
        model = body.get("model", "mock-model")
        compress = st.gzip == "always" or (st.gzip == "when_accepted" and "gzip" in request.headers.get("accept-encoding", ""))
        if body.get("stream"):
            stream = stream_step(st, msg_id, model, step)
            if compress:
                return StreamingResponse(_gzip_stream(stream), media_type="text/event-stream", headers={"content-encoding": "gzip"})
            return StreamingResponse(stream, media_type="text/event-stream")
        if compress:
            raw = json.dumps(full_message(msg_id, model, step)).encode()
            return Response(gzip.compress(raw), media_type="application/json", headers={"content-encoding": "gzip"})
        return JSONResponse(full_message(msg_id, model, step))

    return app


async def _gzip_stream(stream):  # noqa: ANN001, ANN202
    z = zlib.compressobj(wbits=31)  # gzip container
    async for chunk in stream:
        yield z.compress(chunk) + z.flush(zlib.Z_SYNC_FLUSH)
    yield z.flush()


def full_message(msg_id: str, model: str, step: Step) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if step.text:
        content.append({"type": "text", "text": step.text})
    if step.tool:
        content.append({"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex[:20]}", "name": step.tool.name, "input": step.tool.input})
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


async def stream_step(st: MockState, msg_id: str, model: str, step: Step):  # noqa: ANN201
    delay = st.chunk_delay
    yield sse_event(
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": msg_id, "type": "message", "role": "assistant", "model": model, "content": [],
                "stop_reason": None, "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
            },
        },
    )
    yield sse_event("ping", {"type": "ping"})
    idx = 0
    out_tokens = 0
    if step.text:
        yield sse_event("content_block_start", {"type": "content_block_start", "index": idx, "content_block": {"type": "text", "text": ""}})
        for n, piece in enumerate(_chunks(step.text)):
            if delay:
                await asyncio.sleep(delay)
            if n % 4 == 3:
                yield sse_event("ping", {"type": "ping"})
            if st.mode == "drop_mid_stream" and n == 1:
                raise RuntimeError("mock: injected connection drop mid-stream")
            yield sse_event("content_block_delta", {"type": "content_block_delta", "index": idx, "delta": {"type": "text_delta", "text": piece}})
            out_tokens += 3
        yield sse_event("content_block_stop", {"type": "content_block_stop", "index": idx})
        idx += 1
    if step.tool:
        tid = f"toolu_{uuid.uuid4().hex[:20]}"
        yield sse_event("content_block_start", {"type": "content_block_start", "index": idx, "content_block": {"type": "tool_use", "id": tid, "name": step.tool.name, "input": {}}})
        args = json.dumps(step.tool.input)
        for piece in _chunks(args, 24):
            if delay:
                await asyncio.sleep(delay / 2)
            yield sse_event("content_block_delta", {"type": "content_block_delta", "index": idx, "delta": {"type": "input_json_delta", "partial_json": piece}})
            out_tokens += 6
        yield sse_event("content_block_stop", {"type": "content_block_stop", "index": idx})
    if st.mode == "end_without_stop":
        return  # close the stream cleanly, with no message_delta / message_stop
    yield sse_event(
        "message_delta",
        {"type": "message_delta", "delta": {"stop_reason": "tool_use" if step.tool else "end_turn", "stop_sequence": None}, "usage": {"output_tokens": max(out_tokens, 1)}},
    )
    yield sse_event("message_stop", {"type": "message_stop"})


def main() -> None:
    import uvicorn

    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--name", default="mock")
    p.add_argument("--key-file", type=Path)
    p.add_argument("--log", type=Path)
    p.add_argument("--chunk-delay", type=float, default=0.0, help="seconds between streamed text chunks")
    a = p.parse_args()
    uvicorn.run(create_app(a.name, a.key_file, a.log, a.chunk_delay), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
