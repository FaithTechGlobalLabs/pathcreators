"""Server-Sent Events helpers for the Anthropic Messages stream format (from the E02.S1 spike).

``SSEAligner`` cuts a byte stream at event boundaries: the proxy forwards only **complete**
events, each byte for byte, and keeps a partial event back until its end arrives. So when an
upstream stream stops halfway through an event, the builder never receives half an event
glued to the gateway's own ``error`` event. Boundaries are found on the accumulated buffer,
so an event, or a ``\\r\\n`` line ending, split across two chunks is handled.

``SSEParser`` reads events out of complete event bytes (``\\n`` or ``\\r\\n`` line endings;
a bare ``\\r`` line ending, which Anthropic never sends, is not supported).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

MAX_BUFFERED_EVENT_BYTES = 8 * 1024 * 1024
"""A partial event larger than this is passed on unparsed rather than held back for ever."""

_BOUNDARY = re.compile(rb"(?:\r\n|\n)(?:\r\n|\n)")


def sse_event(event: str, data: dict[str, Any]) -> bytes:
    """One SSE event, encoded the way the Anthropic API does (event line + data line)."""
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


@dataclass(frozen=True)
class SSEEvent:
    event: str | None
    data: str

    def json(self) -> Any:
        return json.loads(self.data)


class SSEAligner:
    """Feed raw chunks; get back the bytes of the complete events so far, unchanged."""

    def __init__(self) -> None:
        self._buf = b""
        self.overflowed = False

    @property
    def pending(self) -> bytes:
        """Bytes of an event that has started but not ended."""
        return self._buf

    def feed(self, chunk: bytes) -> bytes:
        self._buf += chunk
        end = 0
        for match in _BOUNDARY.finditer(self._buf):
            end = match.end()
        if end == 0:
            if len(self._buf) > MAX_BUFFERED_EVENT_BYTES:
                # One giant event: stop holding it back (it is forwarded, just not parsed).
                out, self._buf, self.overflowed = self._buf, b"", True
                return out
            return b""
        out, self._buf = self._buf[:end], self._buf[end:]
        return out


def parse_events(complete: bytes) -> list[SSEEvent]:
    """The events in ``complete``, which must end at an event boundary."""
    events: list[SSEEvent] = []
    for raw in complete.replace(b"\r\n", b"\n").split(b"\n\n"):
        event = _parse(raw.decode("utf-8", errors="replace"))
        if event is not None:
            events.append(event)
    return events


class SSEParser:
    """Incremental parser: feed raw chunks, get complete events back."""

    def __init__(self) -> None:
        self._aligner = SSEAligner()

    @property
    def pending(self) -> bytes:
        return self._aligner.pending

    def feed(self, chunk: bytes) -> list[SSEEvent]:
        return parse_events(self._aligner.feed(chunk))


def _parse(raw: str) -> SSEEvent | None:
    event: str | None = None
    data_lines: list[str] = []
    for line in raw.split("\n"):
        if not line or line.startswith(":"):
            continue
        name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if name == "event":
            event = value
        elif name == "data":
            data_lines.append(value)
    if event is None and not data_lines:
        return None
    return SSEEvent(event=event, data="\n".join(data_lines))
