"""An HTTP(S) proxy that refuses everything and logs where it was asked to go (from E02.S1).

Claude Code runs with ``HTTPS_PROXY``/``HTTP_PROXY`` pointing here and ``NO_PROXY=127.0.0.1``,
so any traffic not bound for the local gateway (the real Anthropic API, telemetry, update
checks) is logged and blocked instead of leaving the machine.

    python -m tests.gateway.fakes.egress_trap --port 59212 --log trap.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import time
from pathlib import Path


def _append(log: Path, line: str) -> None:
    with log.open("a") as fh:
        fh.write(json.dumps({"ts": time.time(), "request_line": line}) + "\n")


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, log: Path) -> None:
    try:
        line = (await asyncio.wait_for(reader.readline(), 5)).decode(errors="replace").strip()
        if line:  # an empty line is a bare connect (a readiness probe), not a request
            _append(log, line)
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
    except (TimeoutError, OSError):
        pass
    finally:
        writer.close()


async def serve(port: int, log: Path) -> None:
    server = await asyncio.start_server(lambda r, w: handle(r, w, log), "127.0.0.1", port)
    async with server:
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    args.log.parent.mkdir(parents=True, exist_ok=True)
    args.log.touch()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(args.port, args.log))


if __name__ == "__main__":
    main()
