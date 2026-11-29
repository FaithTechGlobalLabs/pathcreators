"""Use the fake Mobbin from tests: in-process (no port) or served (a uvicorn thread on a port
the kernel picks).

    fake = FakeMobbin.create()
    client = fake.client()                 # a RealMobbinClient talking to the fake app

    with running_fake_mobbin() as fake:    # a real HTTP server on 127.0.0.1
        fake.api_url

The key is generated per run; nothing is read from or written to ``.secrets/``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx2 as httpx
import uvicorn
from fastapi import FastAPI

from pathcreators.integrations.mobbin import RealMobbinClient
from tests.fakes.mobbin.server import FakeMobbinState, create_app
from tests.ports import bound_socket

IN_PROCESS_URL = "http://fake-mobbin.invalid"


@dataclass
class FakeMobbin:
    state: FakeMobbinState
    app: FastAPI

    @classmethod
    def create(cls, api_url: str = IN_PROCESS_URL, log: Path | None = None) -> FakeMobbin:
        state = FakeMobbinState(base_url=api_url, log=log)
        return cls(state, create_app(state))

    @property
    def key(self) -> str:
        return self.state.key

    @property
    def api_url(self) -> str:
        return self.state.base_url

    def http(self) -> httpx.AsyncClient:
        """An HTTP client whose requests go straight to the fake app (no sockets)."""
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), timeout=10)

    def client(
        self, *, key: str | None = None, http: httpx.AsyncClient | None = None
    ) -> RealMobbinClient:
        return RealMobbinClient(
            self.key if key is None else key, http=http or self.http(), api_url=self.api_url
        )


@contextmanager
def running_fake_mobbin(port: int = 0, log: Path | None = None) -> Iterator[FakeMobbin]:
    sock = bound_socket(port)
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    fake = FakeMobbin.create(url, log=log)
    server = uvicorn.Server(
        uvicorn.Config(fake.app, log_config=None, access_log=False, lifespan="off")
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:  # pragma: no cover
            raise RuntimeError("the fake Mobbin did not start")
        time.sleep(0.02)
    try:
        yield fake
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
