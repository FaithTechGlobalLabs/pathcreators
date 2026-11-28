"""Mock OpenAI-compatible chat-completions provider (stands in for a non-Claude model).

Plays the same scripts as the Anthropic mock (scenario.py), but on the OpenAI
wire format: `tool_calls` with streamed argument fragments, `[DONE]`, usage
in the last chunk. Used to prove the translation adapter end to end with the
real Claude Code client.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from mocks.anthropic_mock import auth_seen
from mocks.scenario import Conversation, Step, next_step


def conversation_from_openai(body: dict[str, Any]) -> Conversation:
    conv = Conversation()
    texts: list[str] = []
    conv.tool_names = {t["function"]["name"] for t in body.get("tools", []) or [] if t.get("type") == "function"}
    prev = ""
    for m in body.get("messages", []):
        c = m.get("content")
        text = c if isinstance(c, str) else "\n".join(p.get("text", "") for p in c or [] if p.get("type") == "text")
        texts.append(text or "")
        if m["role"] == "tool":
            conv.tool_results_after_last_text += 1
        elif m["role"] == "user" and prev in ("user", "system") and conv.user_texts:
            conv.user_texts[-1] += "\n" + (text or "")  # consecutive user/system turns form one turn
        elif m["role"] == "user":
            conv.user_texts.append(text or "")
            conv.tool_results_after_last_text = 0
        prev = m["role"]
    conv.system_text = "\n".join(texts)
    return conv


def _chunk(cid: str, model: str, delta: dict[str, Any], finish: str | None = None) -> bytes:
    obj = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model,
           "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(obj)}\n\n".encode()


def create_app(name: str = "openai-mock", key_file: Path | None = None, log: Path | None = None, chunk_delay: float = 0.0) -> FastAPI:
    app = FastAPI()
    app.state.requests = []
    app.state.auth = []  # credential fingerprints per request (never the values)
    app.state.mode = "ok"  # ok | bad_json | end_without_done

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "name": name}

    @app.post("/v1/chat/completions")
    async def completions(request: Request):  # noqa: ANN202
        body = await request.json()
        conv = conversation_from_openai(body)
        step = next_step(conv)
        entry = {"ts": time.time(), "upstream": name, "model": body.get("model"), "stream": bool(body.get("stream")),
                 "n_messages": len(body.get("messages", [])), "tools": sorted(conv.tool_names),
                 "roles": [m["role"] for m in body.get("messages", [])], "reply_tool": step.tool.name if step.tool else None}
        app.state.requests.append(body)
        app.state.auth.append(auth_seen(request))
        if log:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a") as fh:
                fh.write(json.dumps(entry) + "\n")
        if key_file is not None and request.headers.get("authorization") != f"Bearer {key_file.read_text().strip()}":
            return JSONResponse({"error": {"message": "mock: bad key", "type": "invalid_request_error"}}, status_code=401)
        cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        model = body.get("model", "mock-oss")
        if body.get("stream"):
            return StreamingResponse(stream(cid, model, step, chunk_delay, app.state.mode), media_type="text/event-stream")
        msg: dict[str, Any] = {"role": "assistant", "content": step.text or None}
        if step.tool:
            msg["tool_calls"] = [{"id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                                  "function": {"name": step.tool.name, "arguments": json.dumps(step.tool.input)}}]
        return {"id": cid, "object": "chat.completion", "model": model,
                "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if step.tool else "stop"}],
                "usage": {"prompt_tokens": 90, "completion_tokens": 15, "total_tokens": 105}}

    return app


async def stream(cid: str, model: str, step: Step, delay: float, mode: str = "ok"):  # noqa: ANN201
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
        yield _chunk(cid, model, {"tool_calls": [{"index": 0, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                                                  "function": {"name": step.tool.name, "arguments": ""}}]})
        for i in range(0, len(args), 16):
            yield _chunk(cid, model, {"tool_calls": [{"index": 0, "function": {"arguments": args[i : i + 16]}}]})
    if mode == "end_without_done":
        return  # connection closes cleanly, no finish_reason, no [DONE]
    yield _chunk(cid, model, {}, "tool_calls" if step.tool else "stop")
    usage = {"id": cid, "object": "chat.completion.chunk", "model": model, "choices": [],
             "usage": {"prompt_tokens": 90, "completion_tokens": 15, "total_tokens": 105}}
    yield f"data: {json.dumps(usage)}\n\n".encode()
    yield b"data: [DONE]\n\n"


def main() -> None:
    import uvicorn

    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--name", default="openai-mock")
    p.add_argument("--key-file", type=Path)
    p.add_argument("--log", type=Path)
    p.add_argument("--chunk-delay", type=float, default=0.0)
    a = p.parse_args()
    uvicorn.run(create_app(a.name, a.key_file, a.log, a.chunk_delay), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
