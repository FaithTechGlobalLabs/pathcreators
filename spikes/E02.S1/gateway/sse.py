"""Minimal Server-Sent Events helpers for the Anthropic Messages stream format."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any


def sse_event(event: str, data: dict[str, Any]) -> bytes:
    """Encode one SSE event the way the Anthropic API does (event line + data line)."""
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


@dataclass
class SSEEvent:
    event: str | None
    data: str

    def json(self) -> Any:
        return json.loads(self.data)


class SSEParser:
    """Incremental SSE parser: feed bytes, get complete events back.

    Used as a passive tap (metering) on passthrough streams and to read
    OpenAI-style `data:` streams in the translation adapter.
    """

    def __init__(self) -> None:
        self._buf = b""

    def feed(self, chunk: bytes) -> list[SSEEvent]:
        self._buf += chunk.replace(b"\r\n", b"\n")
        events: list[SSEEvent] = []
        while b"\n\n" in self._buf:
            raw, self._buf = self._buf.split(b"\n\n", 1)
            ev = self._parse(raw.decode("utf-8", errors="replace"))
            if ev is not None:
                events.append(ev)
        return events

    @staticmethod
    def _parse(raw: str) -> SSEEvent | None:
        event: str | None = None
        data_lines: list[str] = []
        for line in raw.split("\n"):
            if not line or line.startswith(":"):
                continue
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                event = value
            elif field == "data":
                data_lines.append(value)
        if event is None and not data_lines:
            return None
        return SSEEvent(event=event, data="\n".join(data_lines))


async def iter_sse(byte_iter: AsyncIterator[bytes]) -> AsyncIterator[SSEEvent]:
    parser = SSEParser()
    async for chunk in byte_iter:
        for ev in parser.feed(chunk):
            yield ev
