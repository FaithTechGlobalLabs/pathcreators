"""The worker's liveness endpoint: ``GET /healthz`` on the pod's ``http`` port.

200 while the job loop runs, 503 once it has stopped (so Kubernetes restarts the pod).
Anything else is 404. Standard library only; it reads at most one request line and the
headers, never a body.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable

import structlog

log = structlog.get_logger(__name__)

HEALTH_PATHS = frozenset({"/healthz", "/readyz"})
MAX_HEADER_BYTES = 8192


def _response(status: str, body: str) -> bytes:
    data = body.encode()
    return (
        f"HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
        f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n"
    ).encode() + data


class HealthServer:
    def __init__(self, healthy: Callable[[], bool], *, host: str, port: int) -> None:
        self._healthy = healthy
        self.host = host
        self.port = port
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        for sock in self._server.sockets:
            self.port = int(sock.getsockname()[1])
            break
        log.info("jobs.health_listening", port=self.port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(5):
                head = await reader.readuntil(b"\r\n\r\n")
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()
            return
        parts = head[:MAX_HEADER_BYTES].split(b"\r\n", 1)[0].split()
        path = parts[1].decode("ascii", "replace").split("?", 1)[0] if len(parts) >= 2 else ""
        if parts[:1] != [b"GET"] or path not in HEALTH_PATHS:
            writer.write(_response("404 Not Found", "not found\n"))
        elif self._healthy():
            writer.write(_response("200 OK", "ok\n"))
        else:
            writer.write(_response("503 Service Unavailable", "the job worker has stopped\n"))
        with contextlib.suppress(ConnectionError):
            await writer.drain()
            writer.close()
            await writer.wait_closed()
