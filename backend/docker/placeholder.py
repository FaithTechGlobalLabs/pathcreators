"""Stand-in for a process role whose entrypoint has not been written yet.

    python placeholder.py gateway|worker PORT

It logs one JSON line saying which story adds the real entrypoint, then serves a liveness
endpoint (``/healthz``) so the Kubernetes deployment, probes and mounted secrets can be
tested end to end. Every other path answers 503. Standard library only.
"""

from __future__ import annotations

import json
import signal
import sys
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import FrameType

OWNERS = {"gateway": "E06.S2 (pathcreators.gateway.app)", "worker": "E05.S3 (pathcreators.jobs)"}


def log(event: str, **fields: object) -> None:
    line = {"event": event, "timestamp": datetime.now(UTC).isoformat(), **fields}
    print(json.dumps(line), flush=True)


class Handler(BaseHTTPRequestHandler):
    role = "unknown"

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send(200, {"status": "ok", "role": self.role, "placeholder": True})
        else:
            self._send(503, {"detail": f"{self.role} is not implemented yet"})

    def do_POST(self) -> None:
        # Read the whole body, so callers (and the 32 MiB edge limit test) see it arrived.
        remaining = int(self.headers.get("Content-Length") or 0)
        received = 0
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 1 << 20))
            if not chunk:
                break
            received += len(chunk)
            remaining -= len(chunk)
        self._send(503, {"detail": f"{self.role} is not implemented yet", "received_bytes": received})

    def _send(self, status: int, body: dict[str, object]) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return  # probes every few seconds would flood the log


def main() -> None:
    role = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
    secrets_dir = Path("/run/secrets")
    mounted = []
    if secrets_dir.is_dir():
        mounted = sorted(p.name for p in secrets_dir.iterdir() if not p.name.startswith("."))
    log(
        "placeholder.start",
        role=role,
        port=port,
        implemented_by=OWNERS.get(role, "a later story"),
        secret_files=mounted,  # names only, never values
    )
    Handler.role = role
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104 - container port

    def stop(signum: int, _frame: FrameType | None) -> None:
        log("placeholder.stop", role=role, signal=signum)
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    server.serve_forever()


if __name__ == "__main__":
    main()
