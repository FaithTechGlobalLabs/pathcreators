from __future__ import annotations

import json

from gateway.sse import SSEParser
from gateway.translate import OpenAIStreamTranslator, anthropic_to_openai, openai_error_to_anthropic, openai_to_anthropic


def test_request_translation_full_round_trip() -> None:
    body = {
        "model": "claude-x",
        "max_tokens": 500,
        "stream": True,
        "temperature": 0.2,
        "stop_sequences": ["END"],
        "system": [{"type": "text", "text": "attribution", "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": "You are Claude Code."}],
        "tools": [
            {"name": "Write", "description": "w", "input_schema": {"type": "object"}},
            {"type": "web_search_20250305", "name": "web_search"},
        ],
        "tool_choice": {"type": "any"},
        "messages": [
            {"role": "user", "content": "build it"},
            {"role": "assistant", "content": [{"type": "thinking", "thinking": "hmm", "signature": "s"}, {"type": "text", "text": "ok"},
                                              {"type": "tool_use", "id": "toolu_1", "name": "Write", "input": {"file_path": "/a"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": [{"type": "text", "text": "written"}]},
                                         {"type": "text", "text": "<system-reminder>x</system-reminder>"},
                                         {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAA"}}]},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_2", "name": "Bash", "input": {"command": "false"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_2", "content": "exit 1", "is_error": True}]},
        ],
    }
    out = anthropic_to_openai(body, "oss-coder")
    assert out["model"] == "oss-coder" and out["stream"] and out["stream_options"] == {"include_usage": True}
    assert out["stop"] == ["END"] and out["temperature"] == 0.2 and out["tool_choice"] == "required"
    assert [t["function"]["name"] for t in out["tools"]] == ["Write"]  # server tool dropped
    roles = [m["role"] for m in out["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "user", "assistant", "tool"]
    assert out["messages"][0]["content"] == "attribution\n\nYou are Claude Code."
    asst = out["messages"][2]
    assert asst["content"] == "ok" and json.loads(asst["tool_calls"][0]["function"]["arguments"]) == {"file_path": "/a"}
    assert out["messages"][3] == {"role": "tool", "tool_call_id": "toolu_1", "content": "written"}
    assert out["messages"][4]["content"][1]["image_url"]["url"] == "data:image/png;base64,AAA"
    assert out["messages"][5]["content"] is None
    assert out["messages"][6]["content"] == "Error: exit 1"


def test_tool_choice_named() -> None:
    out = anthropic_to_openai({"messages": [], "tools": [{"name": "X", "input_schema": {}}], "tool_choice": {"type": "tool", "name": "X"}}, "m")
    assert out["tool_choice"] == {"type": "function", "function": {"name": "X"}}


def test_non_stream_response() -> None:
    resp = {"id": "c1", "choices": [{"message": {"content": "hi", "tool_calls": [{"id": "call_1", "function": {"name": "Bash", "arguments": "{\"command\": \"ls\"}"}}]},
                                     "finish_reason": "stop"}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}
    out = openai_to_anthropic(resp, "claude-x")
    assert out["stop_reason"] == "tool_use"  # tool call wins even if provider said "stop"
    assert out["content"][1] == {"type": "tool_use", "id": "call_1", "name": "Bash", "input": {"command": "ls"}}
    assert out["usage"] == {"input_tokens": 7, "output_tokens": 3} and out["model"] == "claude-x"


def test_stream_translation_produces_valid_anthropic_sequence() -> None:
    tr = OpenAIStreamTranslator("claude-x")
    chunks = [
        {"choices": [{"delta": {"role": "assistant", "content": ""}}]},
        {"choices": [{"delta": {"content": "Let me "}}]},
        {"choices": [{"delta": {"content": "write."}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_a", "function": {"name": "Write", "arguments": ""}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{\"file_path\": "}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"/a\"}"}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "call_b", "function": {"name": "Bash", "arguments": "{}"}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 5}},
    ]
    raw = tr.start() + b"".join(b for c in chunks for b in tr.feed(c)) + b"".join(tr.end())
    evs = [(e.event, e.json()) for e in SSEParser().feed(raw)]
    names = [n for n, _ in evs]
    assert names == ["message_start", "content_block_start", "content_block_delta", "content_block_delta", "content_block_stop",
                     "content_block_start", "content_block_delta", "content_block_delta", "content_block_stop",
                     "content_block_start", "content_block_delta", "content_block_stop", "message_delta", "message_stop"]
    starts = [d for n, d in evs if n == "content_block_start"]
    assert [s["index"] for s in starts] == [0, 1, 2]
    assert starts[1]["content_block"] == {"type": "tool_use", "id": "call_a", "name": "Write", "input": {}}
    args = "".join(d["delta"]["partial_json"] for n, d in evs if n == "content_block_delta" and d["index"] == 1)
    assert json.loads(args) == {"file_path": "/a"}
    md = [d for n, d in evs if n == "message_delta"][0]
    assert md["delta"]["stop_reason"] == "tool_use" and md["usage"]["output_tokens"] == 5


def test_stream_text_only_end_turn() -> None:
    tr = OpenAIStreamTranslator("m")
    out = tr.feed({"choices": [{"delta": {"content": "hi"}, "finish_reason": "length"}]}) + tr.end()
    md = [e.json() for e in SSEParser().feed(b"".join(out)) if e.event == "message_delta"][0]
    assert md["delta"]["stop_reason"] == "max_tokens"


def test_error_translation() -> None:
    err = openai_error_to_anthropic(429, b'{"error": {"message": "slow down"}}')
    assert err["error"]["type"] == "rate_limit_error" and "slow down" in err["error"]["message"]


def _assert_sequential_blocks(evs: list[tuple[str | None, dict]]) -> None:
    """Every delta/stop must target the one block that is currently open."""
    open_idx = None
    for name, d in evs:
        if name == "content_block_start":
            assert open_idx is None, f"block {d['index']} started while {open_idx} still open"
            open_idx = d["index"]
        elif name in ("content_block_delta", "content_block_stop"):
            assert d["index"] == open_idx, f"{name} for {d['index']} but open block is {open_idx}"
            if name == "content_block_stop":
                open_idx = None
    assert open_idx is None


def test_text_after_tool_call_does_not_break_block_indexes() -> None:
    tr = OpenAIStreamTranslator("m")
    chunks = [
        {"choices": [{"delta": {"content": "Writing."}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_a", "function": {"name": "Write", "arguments": "{\"file_path\": "}}]}}]},
        {"choices": [{"delta": {"content": " (trailing note)"}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"/a\"}"}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    ]
    raw = tr.start() + b"".join(b for c in chunks for b in tr.feed(c)) + b"".join(tr.end())
    evs = [(e.event, e.json()) for e in SSEParser().feed(raw)]
    _assert_sequential_blocks(evs)
    starts = [d["content_block"]["type"] for n, d in evs if n == "content_block_start"]
    assert starts == ["text", "tool_use", "text"]
    args = "".join(d["delta"]["partial_json"] for n, d in evs if n == "content_block_delta" and d["index"] == 1)
    assert json.loads(args) == {"file_path": "/a"}
    trailing = [d["delta"]["text"] for n, d in evs if n == "content_block_delta" and d["index"] == 2]
    assert trailing == [" (trailing note)"]


def test_interleaved_tool_arguments_are_a_protocol_error() -> None:
    import pytest

    tr = OpenAIStreamTranslator("m")
    tr.feed({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "A", "arguments": "{"}}]}}]})
    tr.feed({"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "b", "function": {"name": "B", "arguments": "{}"}}]}}]})
    with pytest.raises(ValueError):
        tr.feed({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]}}]})


def test_max_tokens_clamped_to_provider_limit() -> None:
    body = {"messages": [], "max_tokens": 64000}
    assert anthropic_to_openai(body, "m", max_tokens_limit=8192)["max_tokens"] == 8192
    assert anthropic_to_openai(dict(body, max_tokens=1000), "m", max_tokens_limit=8192)["max_tokens"] == 1000
    assert anthropic_to_openai(body, "m")["max_tokens"] == 64000
