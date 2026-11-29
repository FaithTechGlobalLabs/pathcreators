"""Use the fake Miro from tests (in-process, no port) or serve it (a uvicorn thread).

    fake = FakeMiro.create()            # template board seeded, token generated
    boards = fake.team_boards()         # TeamBoards whose MiroClient talks to the fake app
    set_team_boards(boards)             # what outbox subscribers will use

    with running_fake_miro(port=59411) as fake:   # a real HTTP server on 127.0.0.1
        fake.api_url

The token is generated per run; nothing is read from or written to ``.secrets/``.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

import httpx2 as httpx
import uvicorn
from fastapi import FastAPI

from pathcreators.integrations.miro import MiroClient, MiroSettings, TeamBoards
from tests.fakes.miro.server import create_app
from tests.fakes.miro.state import Board, FakeMiroState, Fault

IN_PROCESS_URL = "http://fake-miro.invalid"


async def _no_sleep(_seconds: float) -> None:
    return None


@dataclass
class FakeMiro:
    state: FakeMiroState
    app: FastAPI
    api_url: str
    template: Board

    @classmethod
    def create(cls, api_url: str = IN_PROCESS_URL) -> FakeMiro:
        state = FakeMiroState()
        template = state.add_template()
        return cls(state, create_app(state, api_url), api_url, template)

    @property
    def token(self) -> str:
        return self.state.token

    def settings(self, **overrides: Any) -> MiroSettings:
        values: dict[str, Any] = {
            "miro_access_token": self.token,
            "miro_api_url": self.api_url,
            "miro_template_board_id": self.template.id,
            "miro_team_id": self.state.team_id,
            **overrides,
        }
        return MiroSettings(**values)

    def client(
        self,
        *,
        token: str | None = None,
        sleep: Callable[[float], Awaitable[None]] = _no_sleep,
        **kwargs: Any,
    ) -> MiroClient:
        """A real ``MiroClient`` whose requests go straight to the fake app (no sockets)."""
        return MiroClient(
            token=self.token if token is None else token,
            api_url=self.api_url,
            transport=httpx.ASGITransport(app=self.app),
            sleep=sleep,
            **kwargs,
        )

    def team_boards(self, **settings: Any) -> TeamBoards:
        return TeamBoards(self.client(), self.settings(**settings))

    def fail_next(
        self,
        kind: Literal["rate_limit", "server_error"],
        *,
        method: str | None = None,
        path_prefix: str = "/v2/",
        count: int = 1,
        retry_after: float = 1.0,
        send_retry_after: bool = False,
    ) -> None:
        """Answer the next ``count`` matching calls with a 429 or a 503."""
        self.state.faults.append(
            Fault(kind, method, path_prefix, count, retry_after, send_retry_after)
        )

    def copies(self) -> list[Board]:
        """Boards copied from the template, oldest first."""
        return [b for b in self.state.boards.values() if b.copied_from == self.template.id]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@contextmanager
def running_fake_miro(port: int | None = None) -> Iterator[FakeMiro]:
    """Serve the fake Miro on 127.0.0.1 in a thread (the local dev stack, scripted demos)."""
    port = port or free_port()
    fake = FakeMiro.create(f"http://127.0.0.1:{port}")
    server = uvicorn.Server(
        uvicorn.Config(fake.app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError(f"fake Miro on port {port} did not start")
        time.sleep(0.02)
    try:
        yield fake
    finally:
        server.should_exit = True
        thread.join(timeout=5)
