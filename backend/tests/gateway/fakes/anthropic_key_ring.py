"""The fake Anthropic API with keys that can be created and revoked while it runs (E12.S4).

Like a provider's console: the keys it accepts are the lines of ``--keys-file``, read again on
every request, so a test adds the new key, rotates it in PathCreators, then revokes the old
one by rewriting the file. A refused request is answered like Anthropic (401
``authentication_error``) and logged with ``"rejected": true``; accepted requests are played
and logged by ``anthropic_upstream``. The log holds key fingerprints only, never a key.

    python -m tests.gateway.fakes.anthropic_key_ring --fd 5 --keys-file KEYS --log LOG

``--fd`` serves on a listening socket the caller bound (and passed down), so no port is ever
picked twice; ``--port 0 --port-file F`` binds any free port and writes it to ``F``.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from starlette.types import ASGIApp, Receive, Scope, Send

from tests.gateway.fakes.anthropic_upstream import create_app, fingerprint


class KeyRing:
    """ASGI middleware: only requests with an ``x-api-key`` listed in ``keys_file`` pass."""

    def __init__(self, app: ASGIApp, keys_file: Path, name: str, log: Path | None) -> None:
        self.app = app
        self.keys_file = keys_file
        self.name = name
        self.log = log

    def accepted(self) -> set[str]:
        return {line.strip() for line in self.keys_file.read_text().splitlines() if line.strip()}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        key = headers.get("x-api-key")
        if key is not None and key in self.accepted():
            await self.app(scope, receive, send)
            return
        if self.log is not None:
            entry = {
                "ts": time.time(),
                "upstream": self.name,
                "path": scope["path"],
                "x_api_key_sha256": fingerprint(key),
                "rejected": True,
            }
            with self.log.open("a") as fh:
                fh.write(json.dumps(entry) + "\n")
        body = json.dumps(
            {
                "type": "error",
                "error": {"type": "authentication_error", "message": "fake: invalid x-api-key"},
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})


def main() -> None:
    import socket

    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0, help="0: any free port (see --port-file)")
    parser.add_argument("--fd", type=int, help="serve on this inherited, bound socket")
    parser.add_argument("--port-file", type=Path, help="write the port it listens on here")
    parser.add_argument("--name", default="fake")
    parser.add_argument("--keys-file", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--chunk-delay", type=float, default=0.0)
    args = parser.parse_args()
    app = KeyRing(create_app(args.name, None, args.log, args.chunk_delay), args.keys_file,
                  args.name, args.log)  # fmt: skip
    if args.fd is not None:
        sock = socket.socket(fileno=args.fd)
    else:
        sock = socket.socket()
        sock.bind(("127.0.0.1", args.port))
    if args.port_file is not None:
        args.port_file.write_text(str(sock.getsockname()[1]))
    config = uvicorn.Config(app, log_level="warning")
    uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
