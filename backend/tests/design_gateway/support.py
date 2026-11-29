"""An in-process gateway with the design gateway wired to the fake Mobbin, and an MCP client
(the official SDK's Streamable HTTP client) that talks to it without sockets."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import httpx2
from asgi_lifespan import LifespanManager
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from pathcreators.design_gateway.limits import DesignLimiter, MemoryDesignLimiter
from pathcreators.design_gateway.service import DesignGateway, StaticDesignQuotas
from pathcreators.design_gateway.wiring import DesignOverrides
from pathcreators.domain.upstreams import StaticUpstreamSource
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.metering.design import MemoryDesignUsage
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.integrations.mobbin import MobbinClient
from tests.fakes.mobbin.testing import FakeMobbin

BASE = "http://gateway.test"


@dataclass
class DesignHarness:
    app: Any
    """The ASGI app to call (inside the lifespan)."""
    gateway: DesignGateway
    stub: StubAccess
    token: str
    team_id: uuid.UUID
    event_id: uuid.UUID
    mobbin: FakeMobbin
    usage: MemoryDesignUsage
    quotas: StaticDesignQuotas
    limiter: DesignLimiter
    http: httpx2.AsyncClient

    def asgi_client(self, token: str | None) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url=BASE, headers=headers
        )

    @asynccontextmanager
    async def session(self, token: str | None = None) -> AsyncIterator[ClientSession]:
        async with (
            self.asgi_client(token if token is not None else self.token) as client,
            streamable_http_client(f"{BASE}/design/mcp", http_client=client) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            yield session

    async def call(
        self, tool: str, arguments: dict[str, Any], token: str | None = None
    ) -> types.CallToolResult:
        async with self.session(token) as session:
            return await session.call_tool(tool, arguments)

    def builder(self, *, team_id: uuid.UUID | None = None, **kwargs: Any) -> str:
        token = "pcb_" + secrets.token_urlsafe(18)
        self.stub.add_builder(
            token, team_id=team_id or self.team_id, event_id=self.event_id, **kwargs
        )
        return token


def text_of(result: types.CallToolResult) -> str:
    return "\n".join(b.text for b in result.content if isinstance(b, types.TextContent))


@asynccontextmanager
async def design_gateway(
    *,
    quota: int = 20,
    limiter: DesignLimiter | None = None,
    mobbin: MobbinClient | None = None,
) -> AsyncIterator[DesignHarness]:
    token = "pcb_" + secrets.token_urlsafe(18)
    stub = StubAccess()
    event_id = stub.add_event("Build Night Beirut")
    team_id = stub.add_team()
    stub.add_builder(token, team_id=team_id, event_id=event_id)
    fake = FakeMobbin.create()
    http = fake.http()
    usage = MemoryDesignUsage()
    quotas = StaticDesignQuotas({event_id: quota})
    limiter = limiter or MemoryDesignLimiter()
    app = create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource([]),
        credentials=StaticCredentialResolver({}),
        design=DesignOverrides(
            mobbin=mobbin or fake.client(http=http),
            limiter=limiter,
            quotas=quotas,
            usage=usage,
        ),
    )
    try:
        async with LifespanManager(app) as manager:
            yield DesignHarness(
                app=manager.app,
                gateway=app.state.design_gateway,
                stub=stub,
                token=token,
                team_id=team_id,
                event_id=event_id,
                mobbin=fake,
                usage=usage,
                quotas=quotas,
                limiter=limiter,
                http=http,
            )
    finally:
        await http.aclose()
