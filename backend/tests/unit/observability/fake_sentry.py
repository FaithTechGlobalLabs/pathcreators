"""A tiny stand-in for Sentry's ingest: records every envelope it is sent."""

from __future__ import annotations

import gzip
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass
class Envelope:
    path: str
    header: dict[str, Any]
    items: list[tuple[dict[str, Any], bytes]]
    auth: str | None

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(p) for h, p in self.items if h.get("type") == "event"]


@dataclass
class FakeSentry:
    port: int
    envelopes: list[Envelope] = field(default_factory=list)
    received: threading.Event = field(default_factory=threading.Event)

    def dsn(self, project: int = 42) -> str:
        return f"http://publickey@127.0.0.1:{self.port}/{project}"

    def events(self) -> list[dict[str, Any]]:
        return [e for env in self.envelopes for e in env.events()]


def parse_envelope(body: bytes) -> tuple[dict[str, Any], list[tuple[dict[str, Any], bytes]]]:
    """Envelope format: a JSON header line, then (item header line, payload) pairs. A
    payload is ``length`` bytes when the item header says so, else one line."""
    header_line, _, rest = body.partition(b"\n")
    items: list[tuple[dict[str, Any], bytes]] = []
    while rest.strip():
        item_line, _, rest = rest.partition(b"\n")
        if not item_line.strip():
            continue
        item_header = json.loads(item_line)
        length = item_header.get("length")
        if isinstance(length, int):
            payload, rest = rest[:length], rest[length:].removeprefix(b"\n")
        else:
            payload, _, rest = rest.partition(b"\n")
        items.append((item_header, payload))
    return json.loads(header_line), items


@contextmanager
def fake_sentry() -> Iterator[FakeSentry]:
    state: dict[str, FakeSentry] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            header, items = parse_envelope(body)
            server = state["server"]
            server.envelopes.append(
                Envelope(self.path, header, items, self.headers.get("X-Sentry-Auth"))
            )
            server.received.set()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format: str, *args: Any) -> None:
            return

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state["server"] = FakeSentry(port=httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield state["server"]
    finally:
        httpd.shutdown()
        httpd.server_close()
