"""Anthropic Messages ⇄ OpenAI Chat Completions (GW-15, ADR-008).

Promoted from the E02.S1 spike (``spikes/E02.S1/gateway/translate.py``), which ran the real
Claude Code CLI through it, with its review fixes: tool-call blocks indexed in order, text that
arrives after a tool call starts held back (a tool block is never closed while its arguments
still stream), ``max_tokens`` clamped to the provider's limit, and a stream that ends without
``[DONE]``/``finish_reason`` or carries invalid JSON reported as truncated (never an invented
``message_stop``). Hardened here:

* interleaved tool-call arguments, a tool call without a name, and tool arguments that are
  not a JSON object are protocol errors (``UpstreamStreamError``): the proxy ends the stream
  with a retryable error instead of handing Claude Code a broken tool call;
* usage maps cached prompt tokens (``prompt_tokens_details.cached_tokens``) to
  ``cache_read_input_tokens`` and the rest to ``input_tokens``, so metering and quotas see the
  same fields as for Claude (T5);
* ``disable_parallel_tool_use`` → ``parallel_tool_calls: false``; at most 4 stop sequences;
  documents, thinking and redacted thinking are dropped from history; images inside tool
  results become a note;
* provider reasoning fields (``reasoning_content``) are dropped.

Anthropic-only features are lost in translation: extended thinking, prompt caching, server
tools (``web_search_*``), betas. That loss is the capability gap ADR-008 records, and why
other providers are gated per event.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from typing import Any

from pathcreators.gateway.providers.base import UpstreamStreamError
from pathcreators.gateway.providers.sse import sse_event

STOP_REASON = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "content_filter": "refusal",
}
MAX_STOP_SEQUENCES = 4
ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "authentication_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
}
MAX_PROVIDER_MESSAGE = 200


def _blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content or [] if isinstance(b, dict)]


def _system_text(system: Any) -> str:
    if isinstance(system, str):
        return system
    return "\n\n".join(str(b.get("text", "")) for b in _blocks(system) if b.get("type") == "text")


def _tool_result_text(block: Mapping[str, Any]) -> str:
    content = block.get("content", "")
    if isinstance(content, list):
        parts = []
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "text":
                parts.append(str(c.get("text", "")))
            elif c.get("type") in ("image", "document"):
                parts.append(f"[{c.get('type')} omitted: this model can't read it]")
        content = "\n".join(parts)
    return ("Error: " if block.get("is_error") else "") + str(content)


def _image_part(block: Mapping[str, Any]) -> dict[str, Any]:
    src = block.get("source") or {}
    if src.get("type") == "base64":
        url = f"data:{src.get('media_type', 'image/png')};base64,{src.get('data', '')}"
    else:
        url = str(src.get("url", ""))
    return {"type": "image_url", "image_url": {"url": url}}


def _user_messages(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for b in blocks:  # tool results first: they answer the previous assistant turn
        if b.get("type") == "tool_result":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": str(b.get("tool_use_id", "")),
                    "content": _tool_result_text(b),
                }
            )
    parts: list[dict[str, Any]] = []
    for b in blocks:
        if b.get("type") == "text":
            parts.append({"type": "text", "text": str(b.get("text", ""))})
        elif b.get("type") == "image":
            parts.append(_image_part(b))
        elif b.get("type") == "document":
            parts.append({"type": "text", "text": "[document omitted: this model can't read it]"})
    if parts:
        if all(p["type"] == "text" for p in parts):
            out.append({"role": "user", "content": "\n".join(p["text"] for p in parts)})
        else:
            out.append({"role": "user", "content": parts})
    return out


def _assistant_message(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
    calls = [
        {
            "id": str(b.get("id", "")),
            "type": "function",
            "function": {
                "name": str(b.get("name", "")),
                "arguments": json.dumps(b.get("input") or {}),
            },
        }
        for b in blocks
        if b.get("type") == "tool_use"
    ]
    out: dict[str, Any] = {"role": "assistant", "content": text or None}
    if calls:
        out["tool_calls"] = calls
    return out


def to_chat(
    body: Mapping[str, Any], model: str, max_output_tokens: int | None = None
) -> dict[str, Any]:
    """The Chat Completions request for an Anthropic Messages body."""
    msgs: list[dict[str, Any]] = []
    system = _system_text(body.get("system"))
    if system:
        msgs.append({"role": "system", "content": system})
    for m in body.get("messages") or []:
        if not isinstance(m, dict):
            continue
        blocks = _blocks(m.get("content"))
        role = m.get("role")
        if role == "system":  # mid-conversation system entries (newer Claude Code)
            text = "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
            msgs.append({"role": "system", "content": text})
        elif role == "user":
            msgs += _user_messages(blocks)
        else:
            msgs.append(_assistant_message(blocks))
    max_tokens = body.get("max_tokens")
    if not isinstance(max_tokens, int) or max_tokens <= 0:
        max_tokens = 4096
    if max_output_tokens:
        # Claude Code asks for Claude-sized outputs (32k+); many providers refuse more.
        max_tokens = min(max_tokens, max_output_tokens)
    req: dict[str, Any] = {"model": model, "messages": msgs, "max_tokens": max_tokens}
    if body.get("stream"):
        req["stream"] = True
        req["stream_options"] = {"include_usage": True}
    for key in ("temperature", "top_p"):
        if isinstance(body.get(key), int | float):
            req[key] = body[key]
    stops = body.get("stop_sequences")
    if isinstance(stops, list) and stops:
        req["stop"] = [str(s) for s in stops[:MAX_STOP_SEQUENCES]]
    tools = [
        {
            "type": "function",
            "function": {
                "name": str(t.get("name", "")),
                "description": str(t.get("description", "")),
                "parameters": t["input_schema"],
            },
        }
        for t in body.get("tools") or []
        # Server tools (web_search_…, advisor_…) have no input schema: dropped.
        if isinstance(t, dict) and isinstance(t.get("input_schema"), dict)
    ]
    if tools:
        req["tools"] = tools
        choice = body.get("tool_choice") or {}
        kind = choice.get("type", "auto") if isinstance(choice, dict) else "auto"
        if kind == "tool":
            req["tool_choice"] = {"type": "function", "function": {"name": choice.get("name")}}
        else:
            req["tool_choice"] = {"auto": "auto", "any": "required", "none": "none"}.get(
                kind, "auto"
            )
        if isinstance(choice, dict) and choice.get("disable_parallel_tool_use"):
            req["parallel_tool_calls"] = False
    return req


def usage_of(raw: Any) -> dict[str, int]:
    """Anthropic usage fields from a Chat Completions ``usage`` object (T5)."""
    usage = raw if isinstance(raw, dict) else {}

    def number(value: Any) -> int:
        return value if isinstance(value, int) and value >= 0 else 0

    prompt = number(usage.get("prompt_tokens"))
    details = usage.get("prompt_tokens_details")
    cached = number(details.get("cached_tokens")) if isinstance(details, dict) else 0
    cached = min(cached, prompt)
    return {
        "input_tokens": prompt - cached,
        "output_tokens": number(usage.get("completion_tokens")),
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": cached,
    }


def _tool_input(arguments: Any) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return arguments
    try:
        value = json.loads(arguments or "{}")
    except (TypeError, ValueError):
        raise UpstreamStreamError("the provider sent tool arguments that are not JSON") from None
    if not isinstance(value, dict):
        raise UpstreamStreamError("the provider sent tool arguments that are not an object")
    return value


def _new_tool_id() -> str:
    return f"toolu_{uuid.uuid4().hex[:24]}"


def estimated_usage(input_tokens: int, output_chars: int) -> dict[str, int]:
    """Usage when a provider reported none: input from the request size, output at about 4
    characters per token. Callers flag it as an estimate (``UpstreamResponse.usage_estimated``)."""
    return {
        "input_tokens": max(0, input_tokens),
        "output_tokens": -(-output_chars // 4),
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }


def reported_usage(raw: Any) -> bool:
    usage = raw if isinstance(raw, dict) else {}
    return isinstance(usage.get("prompt_tokens"), int) or isinstance(
        usage.get("completion_tokens"), int
    )


def from_chat(
    resp: Mapping[str, Any], requested_model: str, input_estimate: int = 0
) -> dict[str, Any]:
    """An Anthropic Messages response for a non-streaming Chat Completions response. Raises
    ``UpstreamStreamError`` for a response that can't be a valid message. A response cut at
    ``max_tokens`` (``finish_reason=length``) drops a tool call whose arguments were cut off
    and says ``stop_reason: max_tokens``. Without reported usage, ``usage`` is an estimate
    and the message carries ``_usage_estimated`` (removed by the adapter)."""
    choices = resp.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise UpstreamStreamError("the provider response has no choices")
    choice = choices[0]
    truncated = choice.get("finish_reason") == "length"
    msg = choice.get("message") or {}
    content: list[dict[str, Any]] = []
    if isinstance(msg.get("content"), str) and msg["content"]:
        content.append({"type": "text", "text": msg["content"]})
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        if not fn.get("name"):
            raise UpstreamStreamError("the provider sent a tool call without a name")
        try:
            arguments = _tool_input(fn.get("arguments"))
        except UpstreamStreamError:
            if truncated:
                continue  # cut off by max_tokens: no half tool call for Claude Code to run
            raise
        content.append(
            {
                "type": "tool_use",
                "id": tc.get("id") or _new_tool_id(),
                "name": fn["name"],
                "input": arguments,
            }
        )
    stop = STOP_REASON.get(choice.get("finish_reason") or "stop", "end_turn")
    if any(c["type"] == "tool_use" for c in content) and not truncated:
        stop = "tool_use"
    raw_usage = resp.get("usage")
    if reported_usage(raw_usage):
        usage = usage_of(raw_usage)
    else:
        chars = sum(len(c.get("text", "")) for c in content) + sum(
            len(json.dumps(c.get("input", {}))) for c in content if c["type"] == "tool_use"
        )
        usage = estimated_usage(input_estimate, chars)
    message: dict[str, Any] = {
        "id": f"msg_tr_{uuid.uuid4().hex[:24]}",
        "type": "message",
        "role": "assistant",
        "model": requested_model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": usage,
    }
    if not reported_usage(raw_usage):
        message["_usage_estimated"] = True
    return message


class ChatStreamTranslator:
    """Turns ``chat.completion.chunk`` objects into Anthropic SSE events.

    Anthropic content blocks are strictly sequential: once a block is stopped it takes no
    more deltas. So text a provider sends after a tool call has started is held back and
    emitted as one trailing text block at the end.
    """

    def __init__(self, requested_model: str, input_estimate: int = 0) -> None:
        self.model = requested_model
        self.input_estimate = input_estimate
        self.usage_reported = False
        self.usage_estimated = False
        """Set by ``end`` when the provider sent no usage and it was estimated."""
        self.streamed_chars = 0
        self.next_index = 0
        self.open: tuple[str, int] | None = None  # ("text", -1) or ("tool", provider index)
        self.tool_index: dict[int, int] = {}
        self.tool_args: dict[int, list[str]] = {}
        self.closed_tools: set[int] = set()
        self.trailing_text: list[str] = []
        self.finish: str | None = None
        self.saw_tool = False
        self.usage: dict[str, int] = usage_of({})

    def start(self) -> bytes:
        return sse_event(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": f"msg_tr_{uuid.uuid4().hex[:24]}",
                    "type": "message",
                    "role": "assistant",
                    "model": self.model,
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                },
            },
        )

    def _close(self, truncated: bool = False) -> list[bytes]:
        """Stop the open block. ``truncated``: the provider hit max_tokens, so a tool call's
        arguments may be cut off; the block is closed as is, like Anthropic does, and the
        message says ``stop_reason: max_tokens``."""
        if self.open is None:
            return []
        kind, provider_index = self.open
        out: list[bytes] = []
        if kind == "tool":
            args = "".join(self.tool_args.get(provider_index, []))
            if not truncated:
                _tool_input(args or "{}")
            if not args:  # a tool call with no arguments: give Claude Code an empty object
                out.append(
                    sse_event(
                        "content_block_delta",
                        {
                            "type": "content_block_delta",
                            "index": self.next_index - 1,
                            "delta": {"type": "input_json_delta", "partial_json": "{}"},
                        },
                    )
                )
            self.closed_tools.add(provider_index)
        self.open = None
        return [
            *out,
            sse_event(
                "content_block_stop",
                {"type": "content_block_stop", "index": self.next_index - 1},
            ),
        ]

    def _text(self, text: str) -> list[bytes]:
        self.streamed_chars += len(text)
        if self.saw_tool:
            self.trailing_text.append(text)
            return []
        out: list[bytes] = []
        if self.open != ("text", -1):
            out += self._close()
            out.append(
                sse_event(
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": self.next_index,
                        "content_block": {"type": "text", "text": ""},
                    },
                )
            )
            self.open = ("text", -1)
            self.next_index += 1
        out.append(
            sse_event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": self.next_index - 1,
                    "delta": {"type": "text_delta", "text": text},
                },
            )
        )
        return out

    def _tool(self, tc: Mapping[str, Any]) -> list[bytes]:
        out: list[bytes] = []
        provider_index = tc.get("index", 0)
        if not isinstance(provider_index, int):
            raise UpstreamStreamError("the provider sent a tool call without an index")
        fn = tc.get("function") or {}
        args = fn.get("arguments") or ""
        if provider_index not in self.tool_index:
            if not fn.get("name"):
                raise UpstreamStreamError("the provider sent a tool call without a name")
            out += self._close()
            self.tool_index[provider_index] = self.next_index
            self.tool_args[provider_index] = []
            self.saw_tool = True
            out.append(
                sse_event(
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": self.next_index,
                        "content_block": {
                            "type": "tool_use",
                            "id": tc.get("id") or _new_tool_id(),
                            "name": fn["name"],
                            "input": {},
                        },
                    },
                )
            )
            self.open = ("tool", provider_index)
            self.next_index += 1
        elif args and self.open != ("tool", provider_index):
            # Interleaved parallel tool calls: the earlier block is already stopped.
            raise UpstreamStreamError("the provider interleaved arguments of two tool calls")
        if args:
            self.tool_args[provider_index].append(args)
            self.streamed_chars += len(args)
            out.append(
                sse_event(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": self.tool_index[provider_index],
                        "delta": {"type": "input_json_delta", "partial_json": args},
                    },
                )
            )
        return out

    def feed(self, chunk: Mapping[str, Any]) -> list[bytes]:
        out: list[bytes] = []
        if chunk.get("usage") and reported_usage(chunk["usage"]):
            self.usage = usage_of(chunk["usage"])
            self.usage_reported = True
        if isinstance(chunk.get("error"), dict):
            raise UpstreamStreamError("the provider reported an error mid-stream")
        for choice in chunk.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str) and delta["content"]:
                out += self._text(delta["content"])
            for tc in delta.get("tool_calls") or []:
                if isinstance(tc, dict):
                    out += self._tool(tc)
            if choice.get("finish_reason"):
                self.finish = str(choice["finish_reason"])
        return out

    def end(self) -> list[bytes]:
        truncated = self.finish == "length"
        out = self._close(truncated)
        if not self.usage_reported:
            self.usage = estimated_usage(self.input_estimate, self.streamed_chars)
            self.usage_estimated = True
        if self.trailing_text:
            idx = self.next_index
            self.next_index += 1
            out.append(
                sse_event(
                    "content_block_start",
                    {
                        "type": "content_block_start",
                        "index": idx,
                        "content_block": {"type": "text", "text": ""},
                    },
                )
            )
            out.append(
                sse_event(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": idx,
                        "delta": {"type": "text_delta", "text": "".join(self.trailing_text)},
                    },
                )
            )
            out.append(
                sse_event("content_block_stop", {"type": "content_block_stop", "index": idx})
            )
        if truncated:
            stop = "max_tokens"
        elif self.saw_tool:
            stop = "tool_use"
        else:
            stop = STOP_REASON.get(self.finish or "stop", "end_turn")
        out.append(
            sse_event(
                "message_delta",
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": stop, "stop_sequence": None},
                    "usage": self.usage,
                },
            )
        )
        out.append(sse_event("message_stop", {"type": "message_stop"}))
        return out


def chat_error_to_anthropic(status: int, body: bytes) -> dict[str, Any]:
    """An Anthropic error body for a provider error (status kept by the adapter)."""
    message = ""
    try:
        parsed = json.loads(body)
        err = parsed.get("error") if isinstance(parsed, dict) else None
        if isinstance(err, dict):
            message = str(err.get("message") or "")
        elif isinstance(err, str):
            message = err
    except ValueError:
        pass
    text = f"The AI provider refused the request (HTTP {status})"
    if message and status == 400:
        text += f": {message[:MAX_PROVIDER_MESSAGE]}"
    return {
        "type": "error",
        "error": {"type": ERROR_TYPES.get(status, "api_error"), "message": text},
    }
