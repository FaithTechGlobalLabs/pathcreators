"""Local stand-in for the on-call receivers and for Sentry (local staging only).

    python ops_stub.py PORT

* ``POST /alertmanager``           Alertmanager webhook receiver (go-live: email, Slack)
* ``POST /api/<project>/envelope/`` Sentry envelope ingest (go-live: sentry.io)
* ``GET  /events[?kind=alert|sentry]`` what was received, newest last, as JSON
* ``GET  /healthz``

Keeps the last 500 records in memory. Standard library only, so it runs on the stock
Python image with the script mounted from a ConfigMap.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
import threading
import zlib
from collections import deque
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

MAX_BODY = 1024 * 1024
ENVELOPE_PATH = re.compile(r"^/api/(\d+)/envelope/?$")
records: deque[dict[str, Any]] = deque(maxlen=500)
lock = threading.Lock()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def log(record: dict[str, Any]) -> None:
    print(json.dumps(record, separators=(",", ":")), flush=True)  # noqa: T201


def summarise_alerts(payload: dict[str, Any]) -> dict[str, Any]:
    alerts = payload.get("alerts") or []
    return {
        "kind": "alert",
        "received_at": now(),
        "status": payload.get("status"),
        "receiver": payload.get("receiver"),
        "alerts": [
            {
                "name": a.get("labels", {}).get("alertname"),
                "status": a.get("status"),
                "severity": a.get("labels", {}).get("severity"),
                "summary": a.get("annotations", {}).get("summary"),
                "starts_at": a.get("startsAt"),
            }
            for a in alerts
        ],
    }


def parse_envelope(body: bytes) -> tuple[dict[str, Any], list[tuple[dict[str, Any], bytes]]]:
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


def summarise_envelope(project: str, body: bytes) -> dict[str, Any]:
    header, items = parse_envelope(body)
    events = []
    for item_header, payload in items:
        if item_header.get("type") != "event":
            continue
        event = json.loads(payload)
        values = (event.get("exception") or {}).get("values") or [{}]
        events.append(
            {
                "event_id": event.get("event_id"),
                "platform": event.get("platform"),
                "environment": event.get("environment"),
                "release": event.get("release"),
                "component": (event.get("tags") or {}).get("component"),
                "exception": values[-1].get("type"),
                "message": values[-1].get("value") or event.get("message"),
            }
        )
    return {
        "kind": "sentry",
        "received_at": now(),
        "project": project,
        "item_types": [h.get("type") for h, _ in items],
        "has_dsn": bool(header.get("dsn")),
        "events": events,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "pathcreators-ops-stub"

    def _send(self, status: int, body: Any) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return None
        body = self.rfile.read(length)
        encoding = (self.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip":
            body = gzip.decompress(body)
        elif encoding == "deflate":
            body = zlib.decompress(body)
        return body

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/healthz":
            self._send(200, {"status": "ok"})
        elif url.path == "/events":
            kind = parse_qs(url.query).get("kind", [None])[0]
            with lock:
                found = [r for r in records if kind is None or r["kind"] == kind]
            self._send(200, found)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        url = urlsplit(self.path)
        body = self._body()
        if body is None:
            self._send(413, {"error": "too large"})
            return
        try:
            match = ENVELOPE_PATH.match(url.path)
            if url.path == "/alertmanager":
                record = summarise_alerts(json.loads(body))
            elif match:
                record = summarise_envelope(match.group(1), body)
            else:
                self._send(404, {"error": "not found"})
                return
        except (ValueError, KeyError, zlib.error, OSError) as exc:
            self._send(400, {"error": f"unreadable body: {type(exc).__name__}"})
            return
        with lock:
            records.append(record)
        log(record)
        self._send(200, {"id": len(records)})

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104 - in-cluster service
    log({"kind": "start", "port": port, "at": now()})
    httpd.serve_forever()


if __name__ == "__main__":
    main()
