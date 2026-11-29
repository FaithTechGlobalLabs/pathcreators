"""A fake OpenAI-compatible Chat Completions provider: a "non-Claude model" (from E02.S1).

Plays the same scripts as the fake Anthropic API (``scenario.py``) on the OpenAI wire format:
``tool_calls`` with streamed argument fragments, ``[DONE]``, usage in the last chunk (with
``prompt_tokens_details.cached_tokens``). ``GET /models`` answers health probes.

Modes (``state.mode``): ``ok``; ``no_usage`` (never reports token usage); ``length_mid_tool``
(hits max_tokens halfway through tool arguments); ``no_tools`` (a weak model that never calls
a tool: it should fail the capability test); ``bad_json``; ``end_without_done``;
``interleaved`` (two tool calls whose argument fragments interleave); ``error429``;
``error500``.

    python -m tests.gateway.fakes.openai_upstream --port 59663 --key-file KEY --log LOG
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from tests.gateway.fakes.anthropic_upstream import FakeState
from tests.gateway.fakes.scenario import Conversation, Step, next_step


def conversation_from_openai(body: dict[str, Any]) -> Conversation:
    conv = Conversation()
    conv.tool_names = {
        t["function"]["name"] for t in body.get("tools", []) or [] if t.get("type") == "function"
    }
    prev = ""
    for m in body.get("messages", []):
        content = m.get("content")
        text = (
            content
            if isinstance(content, str)
            else "\n".join(p.get("text", "") for p in content or [] if p.get("type") == "text")
        ) or ""
        if m["role"] == "tool":
            conv.tool_results_after_last_text += 1
        elif m["role"] == "user" and "cut off mid-stream" in text:
            pass
        elif m["role"] == "user" and prev in ("user", "system") and conv.user_texts:
            conv.user_texts[-1] += "\n" + text
        elif m["role"] == "user":
            conv.user_texts.append(text)
            conv.tool_results_after_last_text = 0
        prev = m["role"]
    return conv


def _chunk(cid: str, model: str, delta: dict[str, Any], finish: str | None = None) -> bytes:
    obj = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(obj)}\n\n".encode()


USAGE = {
    "prompt_tokens": 120,
    "completion_tokens": 15,
    "total_tokens": 135,
    "prompt_tokens_details": {"cached_tokens": 20},
}


async def stream(cid: str, model: str, step: Step, delay: float, mode: str) -> AsyncIterator[bytes]:
    yield _chunk(cid, model, {"role": "assistant", "content": ""})
    if mode == "bad_json":
        yield b"data: {not json\n\n"
        return
    for i in range(0, len(step.text), 10):
        if delay:
            await asyncio.sleep(delay)
        yield _chunk(cid, model, {"content": step.text[i : i + 10]})
    if step.tool:
        args = json.dumps(step.tool.input)
        first = {"index": 0, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "function"}
        yield _chunk(
            cid,
            model,
            {"tool_calls": [{**first, "function": {"name": step.tool.name, "arguments": ""}}]},
        )
        if mode == "interleaved":
            second = {"index": 1, "id": "call_b", "type": "function"}
            yield _chunk(
                cid,
                model,
                {"tool_calls": [{**second, "function": {"name": "Bash", "arguments": ""}}]},
            )
        cut = len(args) // 2 if mode == "length_mid_tool" else len(args)
        for i in range(0, cut, 16):
            yield _chunk(
                cid,
                model,
                {
                    "tool_calls": [
                        {"index": 0, "function": {"arguments": args[i : min(i + 16, cut)]}}
                    ]
                },
            )
    if mode == "length_mid_tool":  # max_tokens reached halfway through the tool arguments
        yield _chunk(cid, model, {}, "length")
        yield b"data: [DONE]\n\n"
        return
    if mode == "end_without_done":
        return
    yield _chunk(cid, model, {}, "tool_calls" if step.tool else "stop")
    if mode == "no_usage":  # a provider that never reports token usage
        yield b"data: [DONE]\n\n"
        return
    usage = {
        "id": cid,
        "object": "chat.completion.chunk",
        "model": model,
        "choices": [],
        "usage": USAGE,
    }
    yield f"data: {json.dumps(usage)}\n\n".encode()
    yield b"data: [DONE]\n\n"


def create_app(
    name: str = "openai-fake",
    key: str | None = None,
    log: Path | None = None,
    chunk_delay: float = 0.0,
) -> FastAPI:
    app = FastAPI()
    state = FakeState(name=name, key=key, log=log, chunk_delay=chunk_delay)
    app.state.fake = state

    def authorized(request: Request) -> bool:
        return state.key is None or request.headers.get("authorization") == f"Bearer {state.key}"

    @app.get("/v1/models")
    async def models(request: Request) -> Response:
        if not authorized(request):
            return JSONResponse({"error": {"message": "bad key"}}, status_code=401)
        if state.mode == "error500":
            return JSONResponse({"error": {"message": "down"}}, status_code=500)
        return JSONResponse({"object": "list", "data": [{"id": "fake-coder", "object": "model"}]})

    @app.post("/v1/chat/completions")
    async def completions(request: Request) -> Response:
        raw = await request.body()
        body = json.loads(raw)
        step = next_step(conversation_from_openai(body))
        if state.mode == "no_tools" and step.tool:
            step = Step(text="I would rather describe it: create hello.py and run it.")
        auth = request.headers.get("authorization", "")
        state.record(
            {
                "ts": time.time(),
                "upstream": name,
                "model": body.get("model"),
                "stream": bool(body.get("stream")),
                "max_tokens": body.get("max_tokens"),
                "roles": [m["role"] for m in body.get("messages", [])],
                "tools": sorted(t["function"]["name"] for t in body.get("tools", []) or []),
                "reply_tool": step.tool.name if step.tool else None,
                "auth_sha256": hashlib.sha256(auth.encode()).hexdigest()[:16],
            },
            raw,
        )
        if not authorized(request):
            return JSONResponse({"error": {"message": "bad key", "type": "auth"}}, status_code=401)
        if state.mode == "error429":
            return JSONResponse(
                {"error": {"message": "slow down"}}, status_code=429, headers={"retry-after": "7"}
            )
        if state.mode == "error500":
            return JSONResponse({"error": {"message": "boom"}}, status_code=500)
        cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        model = body.get("model", "fake-coder")
        if body.get("stream"):
            return StreamingResponse(
                stream(cid, model, step, state.chunk_delay, state.mode),
                media_type="text/event-stream",
            )
        msg: dict[str, Any] = {"role": "assistant", "content": step.text or None}
        if step.tool:
            msg["tool_calls"] = [
                {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "type": "function",
                    "function": {"name": step.tool.name, "arguments": json.dumps(step.tool.input)},
                }
            ]
        return JSONResponse(
            {
                "id": cid,
                "object": "chat.completion",
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": msg,
                        "finish_reason": "tool_calls" if step.tool else "stop",
                    }
                ],
                **({} if state.mode == "no_usage" else {"usage": USAGE}),
            }
        )

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--name", default="openai-fake")
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--chunk-delay", type=float, default=0.0)
    parser.add_argument("--mode", default="ok")
    args = parser.parse_args()
    key = args.key_file.read_text().strip() if args.key_file else None
    app = create_app(args.name, key, args.log, args.chunk_delay)
    app.state.fake.mode = args.mode
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
