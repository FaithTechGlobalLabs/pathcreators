"""Egress trap: an HTTP(S) proxy that refuses everything and logs where it was asked to go.

Claude Code runs with HTTPS_PROXY/HTTP_PROXY pointing here and NO_PROXY=127.0.0.1,
so any traffic that is not to our local gateway (api.anthropic.com, telemetry,
update checks, feature flags...) is logged and blocked instead of leaving the box.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, log: Path) -> None:
    try:
        line = (await asyncio.wait_for(reader.readline(), 5)).decode(errors="replace").strip()
        with log.open("a") as fh:
            fh.write(json.dumps({"ts": time.time(), "request_line": line}) + "\n")
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
    except Exception:  # noqa: BLE001 - a trap never crashes
        pass
    finally:
        writer.close()


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--log", type=Path, required=True)
    a = p.parse_args()
    a.log.parent.mkdir(parents=True, exist_ok=True)
    a.log.touch()
    server = await asyncio.start_server(lambda r, w: handle(r, w, a.log), "127.0.0.1", a.port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
