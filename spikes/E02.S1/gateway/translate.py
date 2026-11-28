"""Anthropic Messages <-> OpenAI Chat Completions translation (GW-15).

Covers what Claude Code needs: system prompt, text, images, tool definitions,
tool_use / tool_result round trips, streaming text and streaming tool-call
arguments, stop reasons and usage. Anthropic-only features (thinking,
cache_control, server tools, betas) are dropped: that is exactly the
capability loss ADR-008 records.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from gateway.sse import sse_event

STOP_REASON = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use", "function_call": "tool_use", "content_filter": "refusal"}


def _blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return list(content or [])


def _system_text(system: Any) -> str:
    if isinstance(system, str):
        return system
    return "\n\n".join(b.get("text", "") for b in system or [] if b.get("type") == "text")


def _tool_result_text(block: dict[str, Any]) -> str:
    content = block.get("content", "")
    if isinstance(content, list):
        parts = []
        for c in content:
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            elif c.get("type") == "image":
                parts.append("[image omitted]")
        content = "\n".join(parts)
    return ("Error: " if block.get("is_error") else "") + str(content)


def _image_part(block: dict[str, Any]) -> dict[str, Any]:
    src = block.get("source", {})
    if src.get("type") == "base64":
        url = f"data:{src.get('media_type', 'image/png')};base64,{src.get('data', '')}"
    else:
        url = src.get("url", "")
    return {"type": "image_url", "image_url": {"url": url}}


def anthropic_to_openai(body: dict[str, Any], model: str, max_tokens_limit: int | None = None) -> dict[str, Any]:
    msgs: list[dict[str, Any]] = []
    system = _system_text(body.get("system"))
    if system:
        msgs.append({"role": "system", "content": system})
    for m in body.get("messages", []):
        blocks = _blocks(m.get("content"))
        if m.get("role") == "system":  # mid-conversation system entries (newer Claude Code)
            msgs.append({"role": "system", "content": "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")})
        elif m.get("role") == "user":
            for b in blocks:
                if b.get("type") == "tool_result":
                    msgs.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": _tool_result_text(b)})
            parts: list[dict[str, Any]] = []
            for b in blocks:
                if b.get("type") == "text":
                    parts.append({"type": "text", "text": b.get("text", "")})
                elif b.get("type") == "image":
                    parts.append(_image_part(b))
            if parts:
                if all(p["type"] == "text" for p in parts):
                    msgs.append({"role": "user", "content": "\n".join(p["text"] for p in parts)})
                else:
                    msgs.append({"role": "user", "content": parts})
        else:
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = [
                {"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b.get("input", {}))}}
                for b in blocks
                if b.get("type") == "tool_use"
            ]
            out: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                out["tool_calls"] = calls
            msgs.append(out)
    max_tokens = body.get("max_tokens", 4096)
    if max_tokens_limit:
        # Claude Code asks for Claude-sized outputs (32k+); many providers reject more than their limit.
        max_tokens = min(max_tokens, max_tokens_limit)
    req: dict[str, Any] = {"model": model, "messages": msgs, "max_tokens": max_tokens}
    if body.get("stream"):
        req["stream"] = True
        req["stream_options"] = {"include_usage": True}
    for src, dst in (("temperature", "temperature"), ("top_p", "top_p")):
        if src in body:
            req[dst] = body[src]
    if body.get("stop_sequences"):
        req["stop"] = body["stop_sequences"]
    tools = [
        {"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t["input_schema"]}}
        for t in body.get("tools", []) or []
        if "input_schema" in t  # server tools (web_search_..., advisor_...) have no schema: dropped
    ]
    if tools:
        req["tools"] = tools
        tc = body.get("tool_choice") or {}
        req["tool_choice"] = {
            "auto": "auto",
            "any": "required",
            "none": "none",
        }.get(tc.get("type", "auto"), {"type": "function", "function": {"name": tc.get("name", "")}})
    return req


def openai_to_anthropic(resp: dict[str, Any], requested_model: str) -> dict[str, Any]:
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content: list[dict[str, Any]] = []
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function", {})
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {"_raw": fn.get("arguments")}
        content.append({"type": "tool_use", "id": tc.get("id") or f"toolu_{uuid.uuid4().hex[:20]}", "name": fn.get("name", ""), "input": args})
    stop = STOP_REASON.get(choice.get("finish_reason") or "stop", "end_turn")
    if any(c["type"] == "tool_use" for c in content):
        stop = "tool_use"
    usage = resp.get("usage") or {}
    return {
        "id": f"msg_{resp.get('id', uuid.uuid4().hex)}",
        "type": "message",
        "role": "assistant",
        "model": requested_model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": usage.get("prompt_tokens", 0), "output_tokens": usage.get("completion_tokens", 0)},
    }


class OpenAIStreamTranslator:
    """Turns OpenAI `chat.completion.chunk` objects into Anthropic SSE events.

    Anthropic content blocks are strictly sequential: once a block is stopped it
    takes no more deltas. So text that a provider sends after a tool call has
    started is held back and emitted as one trailing text block at the end; it
    never closes a tool block whose arguments may still be streaming.
    """

    def __init__(self, requested_model: str) -> None:
        self.model = requested_model
        self.next_index = 0
        self.open: tuple[str, int] | None = None  # ("text", -1) or ("tool", openai_index)
        self.tool_index: dict[int, int] = {}
        self.finish: str | None = None
        self.saw_tool = False
        self.input_tokens = 0
        self.output_tokens = 0
        self.closed_tools: set[int] = set()
        self.trailing_text: list[str] = []

    def start(self) -> bytes:
        return sse_event(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": f"msg_tr_{uuid.uuid4().hex[:16]}", "type": "message", "role": "assistant", "model": self.model,
                    "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0},
                },
            },
        )

    def _close(self) -> list[bytes]:
        if self.open is None:
            return []
        idx = self.next_index - 1
        if self.open[0] == "tool":
            self.closed_tools.add(self.open[1])
        self.open = None
        return [sse_event("content_block_stop", {"type": "content_block_stop", "index": idx})]

    def feed(self, chunk: dict[str, Any]) -> list[bytes]:
        out: list[bytes] = []
        if chunk.get("usage"):
            self.input_tokens = chunk["usage"].get("prompt_tokens", self.input_tokens)
            self.output_tokens = chunk["usage"].get("completion_tokens", self.output_tokens)
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content") and self.saw_tool:
                self.trailing_text.append(delta["content"])
            elif delta.get("content"):
                if self.open != ("text", -1):
                    out += self._close()
                    out.append(sse_event("content_block_start", {"type": "content_block_start", "index": self.next_index, "content_block": {"type": "text", "text": ""}}))
                    self.open = ("text", -1)
                    self.next_index += 1
                out.append(sse_event("content_block_delta", {"type": "content_block_delta", "index": self.next_index - 1, "delta": {"type": "text_delta", "text": delta["content"]}}))
            for tc in delta.get("tool_calls") or []:
                oi = tc.get("index", 0)
                fn = tc.get("function") or {}
                if oi not in self.tool_index:
                    out += self._close()
                    self.tool_index[oi] = self.next_index
                    self.saw_tool = True
                    out.append(
                        sse_event(
                            "content_block_start",
                            {
                                "type": "content_block_start", "index": self.next_index,
                                "content_block": {"type": "tool_use", "id": tc.get("id") or f"toolu_{uuid.uuid4().hex[:20]}", "name": fn.get("name", ""), "input": {}},
                            },
                        )
                    )
                    self.open = ("tool", oi)
                    self.next_index += 1
                elif oi in self.closed_tools and fn.get("arguments"):
                    # Interleaved parallel tool calls: the earlier block is already stopped.
                    raise ValueError(f"provider interleaved arguments for tool call {oi} after it was closed")
                if fn.get("arguments"):
                    out.append(
                        sse_event(
                            "content_block_delta",
                            {"type": "content_block_delta", "index": self.tool_index[oi], "delta": {"type": "input_json_delta", "partial_json": fn["arguments"]}},
                        )
                    )
            if choice.get("finish_reason"):
                self.finish = choice["finish_reason"]
        return out

    def end(self) -> list[bytes]:
        out = self._close()
        if self.trailing_text:
            idx = self.next_index
            self.next_index += 1
            out.append(sse_event("content_block_start", {"type": "content_block_start", "index": idx, "content_block": {"type": "text", "text": ""}}))
            out.append(sse_event("content_block_delta", {"type": "content_block_delta", "index": idx, "delta": {"type": "text_delta", "text": "".join(self.trailing_text)}}))
            out.append(sse_event("content_block_stop", {"type": "content_block_stop", "index": idx}))
        stop = "tool_use" if self.saw_tool else STOP_REASON.get(self.finish or "stop", "end_turn")
        out.append(
            sse_event(
                "message_delta",
                {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens}},
            )
        )
        out.append(sse_event("message_stop", {"type": "message_stop"}))
        return out


def openai_error_to_anthropic(status: int, body: bytes) -> dict[str, Any]:
    try:
        err = json.loads(body).get("error", {})
        message = err.get("message") or body.decode(errors="replace")
    except (ValueError, AttributeError):
        message = body.decode(errors="replace")
    etype = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error", 404: "not_found_error", 429: "rate_limit_error"}.get(status, "api_error")
    return {"type": "error", "error": {"type": etype, "message": f"upstream (translated): {message}"}}
