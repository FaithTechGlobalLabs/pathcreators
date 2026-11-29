"""Anthropic Messages ⇄ OpenAI Chat Completions (E06.S7 T4, promoted from the E02.S1 spike)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pathcreators.gateway.providers.base import UpstreamStreamError
from pathcreators.gateway.providers.sse import SSEParser
from pathcreators.gateway.providers.translate import (
    ChatStreamTranslator,
    chat_error_to_anthropic,
    from_chat,
    to_chat,
    usage_of,
)
from pathcreators.gateway.providers.translation import translate_stream


def _events(chunks: list[bytes]) -> list[tuple[str | None, dict[str, Any]]]:
    return [(e.event, e.json()) for e in SSEParser().feed(b"".join(chunks))]


def test_request_translation_full_round_trip() -> None:
    body = {
        "model": "claude-x",
        "max_tokens": 500,
        "stream": True,
        "temperature": 0.2,
        "stop_sequences": ["A", "B", "C", "D", "E"],
        "system": [
            {"type": "text", "text": "attribution", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "You are Claude Code."},
        ],
        "tools": [
            {"name": "Write", "description": "w", "input_schema": {"type": "object"}},
            {"type": "web_search_20250305", "name": "web_search"},
        ],
        "tool_choice": {"type": "any", "disable_parallel_tool_use": True},
        "messages": [
            {"role": "user", "content": "build it"},
            {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "hmm", "signature": "s"},
                    {"type": "text", "text": "ok"},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Write",
                        "input": {"file_path": "/a"},
                    },
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_1",
                        "content": [
                            {"type": "text", "text": "written"},
                            {"type": "image", "source": {"type": "base64", "data": "AA"}},
                        ],
                    },
                    {"type": "text", "text": "<system-reminder>x</system-reminder>"},
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/png", "data": "AAA"},
                    },
                ],
            },
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_2",
                        "name": "Bash",
                        "input": {"command": "false"},
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_2",
                        "content": "exit 1",
                        "is_error": True,
                    }
                ],
            },
            {"role": "system", "content": [{"type": "text", "text": "mid system"}]},
        ],
    }
    out = to_chat(body, "oss-coder", max_output_tokens=256)
    assert out["model"] == "oss-coder"
    assert out["stream"] is True
    assert out["stream_options"] == {"include_usage": True}
    assert out["max_tokens"] == 256  # clamped
    assert out["stop"] == ["A", "B", "C", "D"]
    assert out["tool_choice"] == "required"
    assert out["parallel_tool_calls"] is False
    assert [t["function"]["name"] for t in out["tools"]] == ["Write"]  # server tool dropped
    roles = [m["role"] for m in out["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "user", "assistant", "tool", "system"]
    assert out["messages"][0]["content"] == "attribution\n\nYou are Claude Code."
    asst = out["messages"][2]
    assert asst["content"] == "ok"
    assert json.loads(asst["tool_calls"][0]["function"]["arguments"]) == {"file_path": "/a"}
    assert out["messages"][3]["content"].startswith("written\n[image omitted")
    assert out["messages"][4]["content"][1]["image_url"]["url"] == "data:image/png;base64,AAA"
    assert out["messages"][5]["content"] is None
    assert out["messages"][6]["content"] == "Error: exit 1"


@pytest.mark.parametrize(
    ("choice", "expected"),
    [
        ({"type": "tool", "name": "X"}, {"type": "function", "function": {"name": "X"}}),
        ({"type": "none"}, "none"),
        ({"type": "auto"}, "auto"),
        (None, "auto"),
    ],
)
def test_tool_choice(choice: Any, expected: Any) -> None:
    body = {"messages": [], "tools": [{"name": "X", "input_schema": {}}], "tool_choice": choice}
    assert to_chat(body, "m")["tool_choice"] == expected


def test_non_stream_response_and_usage_mapping() -> None:
    resp = {
        "id": "c1",
        "choices": [
            {
                "message": {
                    "content": "hi",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "function": {"name": "Bash", "arguments": '{"command": "ls"}'},
                        }
                    ],
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 70,
            "completion_tokens": 3,
            "prompt_tokens_details": {"cached_tokens": 50},
        },
    }
    out = from_chat(resp, "claude-x")
    assert out["stop_reason"] == "tool_use"  # a tool call wins even if the provider said stop
    assert out["content"][1] == {
        "type": "tool_use",
        "id": "call_1",
        "name": "Bash",
        "input": {"command": "ls"},
    }
    assert out["usage"] == {
        "input_tokens": 20,
        "output_tokens": 3,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 50,
    }
    assert out["model"] == "claude-x"


@pytest.mark.parametrize(
    "resp",
    [
        {"choices": []},
        {"choices": [{"message": {"tool_calls": [{"function": {"arguments": "{}"}}]}}]},
        {
            "choices": [
                {"message": {"tool_calls": [{"function": {"name": "X", "arguments": "[1]"}}]}}
            ]
        },
        {
            "choices": [
                {"message": {"tool_calls": [{"function": {"name": "X", "arguments": "{oops"}}]}}
            ]
        },
    ],
)
def test_untranslatable_responses_are_errors(resp: dict[str, Any]) -> None:
    with pytest.raises(UpstreamStreamError):
        from_chat(resp, "m")


def test_usage_of_ignores_garbage() -> None:
    assert usage_of(None)["input_tokens"] == 0
    assert usage_of({"prompt_tokens": -3, "completion_tokens": "x"})["output_tokens"] == 0
    assert usage_of({"prompt_tokens": 5, "prompt_tokens_details": {"cached_tokens": 9}}) == {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 5,
    }


def _chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def test_stream_translation_produces_a_valid_anthropic_sequence() -> None:
    tr = ChatStreamTranslator("claude-x")
    out = [tr.start()]
    out += tr.feed(_chunk({"content": "Hello "}))
    out += tr.feed(_chunk({"content": "there"}))
    out += tr.feed(
        _chunk(
            {
                "tool_calls": [
                    {"index": 0, "id": "call_a", "function": {"name": "Write", "arguments": ""}}
                ]
            }
        )
    )
    out += tr.feed(
        _chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"file_path"'}}]})
    )
    out += tr.feed(_chunk({"content": "late text"}))  # after a tool call started: held back
    out += tr.feed(_chunk({"tool_calls": [{"index": 0, "function": {"arguments": ': "/a"}'}}]}))
    out += tr.feed(
        _chunk(
            {
                "tool_calls": [
                    {"index": 1, "id": "call_b", "function": {"name": "Bash", "arguments": ""}}
                ]
            }
        )
    )
    out += tr.feed(_chunk({}, "tool_calls"))
    out += tr.feed({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 4}})
    out += tr.end()
    evs = _events(out)
    names = [n for n, _ in evs]
    assert names[0] == "message_start"
    assert names[-2:] == ["message_delta", "message_stop"]
    starts = [
        (d["index"], d["content_block"]["type"]) for n, d in evs if n == "content_block_start"
    ]
    assert starts == [(0, "text"), (1, "tool_use"), (2, "tool_use"), (3, "text")]
    stops = [d["index"] for n, d in evs if n == "content_block_stop"]
    assert stops == [0, 1, 2, 3]
    for n, d in evs:  # no delta for a block after its stop
        if n == "content_block_delta":
            assert d["index"] not in stops[: stops.index(d["index"])]
    bash_args = [
        d["delta"]["partial_json"] for n, d in evs if n == "content_block_delta" and d["index"] == 2
    ]
    assert bash_args == ["{}"]  # a tool call without arguments gets an empty object
    delta = next(d for n, d in evs if n == "message_delta")
    assert delta["delta"]["stop_reason"] == "tool_use"
    assert delta["usage"]["input_tokens"] == 9


def test_text_only_stream_ends_the_turn() -> None:
    tr = ChatStreamTranslator("m")
    out = [tr.start(), *tr.feed(_chunk({"content": "hi"}, "stop")), *tr.end()]
    delta = next(d for n, d in _events(out) if n == "message_delta")
    assert delta["delta"]["stop_reason"] == "end_turn"


@pytest.mark.parametrize(
    "chunks",
    [
        # interleaved arguments of two tool calls
        [
            _chunk(
                {
                    "tool_calls": [
                        {"index": 0, "id": "a", "function": {"name": "A", "arguments": ""}}
                    ]
                }
            ),
            _chunk(
                {
                    "tool_calls": [
                        {"index": 1, "id": "b", "function": {"name": "B", "arguments": ""}}
                    ]
                }
            ),
            _chunk({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}),
        ],
        # a tool call without a name
        [_chunk({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]})],
        # arguments that are not an object, detected when the block closes
        [
            _chunk(
                {
                    "tool_calls": [
                        {"index": 0, "id": "a", "function": {"name": "A", "arguments": "[1]"}}
                    ]
                }
            ),
            _chunk({"content": "x"}),
            _chunk({"tool_calls": [{"index": 1, "id": "b", "function": {"name": "B"}}]}),
        ],
        [{"error": {"message": "provider exploded"}}],
    ],
)
def test_protocol_errors_raise(chunks: list[dict[str, Any]]) -> None:
    tr = ChatStreamTranslator("m")

    def play() -> None:
        for chunk in chunks:
            tr.feed(chunk)
        tr.end()

    with pytest.raises(UpstreamStreamError):
        play()


async def _stream(*parts: bytes) -> Any:
    for part in parts:
        yield part


async def test_translate_stream_needs_an_end_marker_and_valid_json() -> None:
    ok = [
        c
        async for c in translate_stream(
            _stream(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n', b"data: [DONE]\n\n"), "m"
        )
    ]
    assert [n for n, _ in _events(ok)][-1] == "message_stop"
    with pytest.raises(UpstreamStreamError, match="ended before"):
        [
            c
            async for c in translate_stream(
                _stream(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'), "m"
            )
        ]
    with pytest.raises(UpstreamStreamError, match="invalid JSON"):
        [c async for c in translate_stream(_stream(b"data: {nope\n\n"), "m")]


async def test_nothing_is_emitted_before_the_providers_first_event() -> None:
    """So the proxy's first-chunk peek still fails over a provider that dies at once."""
    stream = translate_stream(_stream(), "m")
    with pytest.raises(UpstreamStreamError):
        await anext(stream)


def test_error_translation() -> None:
    bad = chat_error_to_anthropic(400, b'{"error": {"message": "context too long"}}')
    assert bad["error"]["type"] == "invalid_request_error"
    assert "context too long" in bad["error"]["message"]
    limited = chat_error_to_anthropic(429, b'{"error": {"message": "secret detail"}}')
    assert limited["error"]["type"] == "rate_limit_error"
    assert "secret detail" not in limited["error"]["message"]  # only 400s quote the provider
    assert chat_error_to_anthropic(401, b"not json")["error"]["type"] == "authentication_error"
    assert chat_error_to_anthropic(503, b"")["error"]["type"] == "api_error"


def test_max_tokens_mid_tool_call_closes_cleanly() -> None:
    tr = ChatStreamTranslator("m")
    out = [tr.start()]
    out += tr.feed(_chunk({"tool_calls": [{"index": 0, "id": "a", "function": {"name": "Write"}}]}))
    out += tr.feed(_chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"file_pa'}}]}))
    out += tr.feed(_chunk({}, "length"))
    out += tr.end()  # no protocol error: the provider ran out of tokens
    evs = _events(out)
    assert [n for n, _ in evs][-1] == "message_stop"
    delta = next(d for n, d in evs if n == "message_delta")
    assert delta["delta"]["stop_reason"] == "max_tokens"
    resp = {
        "choices": [
            {
                "message": {
                    "tool_calls": [{"id": "a", "function": {"name": "W", "arguments": '{"x'}}]
                },
                "finish_reason": "length",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    message = from_chat(resp, "m")
    assert message["stop_reason"] == "max_tokens"
    assert message["content"] == []  # the half tool call is not handed to Claude Code


def test_missing_usage_is_estimated() -> None:
    tr = ChatStreamTranslator("m", input_estimate=250)
    tr.start()
    tr.feed(_chunk({"content": "x" * 40}, "stop"))
    evs = _events(tr.end())
    delta = next(d for n, d in evs if n == "message_delta")
    assert delta["usage"]["input_tokens"] == 250
    assert delta["usage"]["output_tokens"] == 10
    assert tr.usage_estimated
    message = from_chat({"choices": [{"message": {"content": "abcd"}}]}, "m", 99)
    assert message["usage"]["input_tokens"] == 99
    assert message.pop("_usage_estimated") is True
