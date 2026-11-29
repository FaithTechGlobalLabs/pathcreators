"""An in-process gateway wired to fake upstreams, with the access stub (until E06.S1/E05.S4)."""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI

from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.access.pipeline import AccessPipeline, standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.gateway.providers.sse import SSEParser
from pathcreators.gateway.proxy.usage import LogUsageSink, UsageRecord
from pathcreators.gateway.quota.service import QuotaSource
from pathcreators.gateway.quota.store import QuotaStore
from tests.gateway.fakes import anthropic_upstream
from tests.gateway.fakes.anthropic_upstream import FakeState

WRITE_TOOL = {
    "name": "Write",
    "description": "write a file",
    "input_schema": {
        "type": "object",
        "properties": {"file_path": {"type": "string"}, "content": {"type": "string"}},
    },
}


def msg_body(
    text: str, *, stream: bool = True, tools: bool = True, model: str = "claude-sonnet-4-5"
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "max_tokens": 1024,
        "stream": stream,
        "messages": [{"role": "user", "content": [{"type": "text", "text": text}]}],
    }
    if tools:
        body["tools"] = [WRITE_TOOL]
    return body


def events(raw: bytes) -> list[tuple[str | None, dict[str, Any]]]:
    return [(e.event, e.json()) for e in SSEParser().feed(raw)]


def tool_input(evs: list[tuple[str | None, dict[str, Any]]]) -> dict[str, Any]:
    parts = [
        d["delta"]["partial_json"]
        for n, d in evs
        if n == "content_block_delta" and d["delta"]["type"] == "input_json_delta"
    ]
    found: dict[str, Any] = json.loads("".join(parts))
    return found


class MemoryUsageSink:
    """Keeps the records for assertions and still writes the real metadata log line."""

    def __init__(self) -> None:
        self.records: list[UsageRecord] = []
        self._log = LogUsageSink()

    async def record(self, usage: UsageRecord) -> None:
        self.records.append(usage)
        await self._log.record(usage)


@dataclass
class Harness:
    app: FastAPI
    client: httpx.AsyncClient
    stub: StubAccess
    token: str
    fakes: dict[str, FakeState]
    keys: dict[str, str]
    usage: MemoryUsageSink
    health: MemoryHealthStore
    specs: list[UpstreamSpec] = field(default_factory=list)

    def auth(self, **extra: str) -> dict[str, str]:
        return {"authorization": f"Bearer {self.token}", "anthropic-version": "2023-06-01", **extra}

    async def post(
        self, path: str, body: Mapping[str, Any], headers: Mapping[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.post(path, json=dict(body), headers=dict(headers or self.auth()))


def two_key_pool(
    credentials: Mapping[str, uuid.UUID], *, same_tier: bool = False
) -> list[UpstreamSpec]:
    return [
        UpstreamSpec(
            name="key-a",
            type=UpstreamType.ANTHROPIC_API,
            base_url="http://key-a.test",
            credential_id=credentials["key-a"],
            tier=1,
        ),
        UpstreamSpec(
            name="key-b",
            type=UpstreamType.ANTHROPIC_API,
            base_url="http://key-b.test",
            credential_id=credentials["key-b"],
            tier=1 if same_tier else 2,
        ),
    ]


@asynccontextmanager
async def gateway(
    *,
    specs: Callable[[Mapping[str, uuid.UUID]], Sequence[UpstreamSpec]] | None = None,
    same_tier: bool = False,
    policy: RoutingPolicy | None = None,
    extra_mounts: Mapping[str, httpx.AsyncBaseTransport] | None = None,
    access: AccessPipeline | None = None,
    max_request_bytes: int | None = None,
    monkeypatch: pytest.MonkeyPatch | None = None,
    quotas: Callable[[StubAccess], QuotaSource] | None = None,
    quota_store: QuotaStore | None = None,
) -> AsyncIterator[Harness]:
    if max_request_bytes is not None and monkeypatch is not None:
        monkeypatch.setenv("PATHCREATORS_GATEWAY_MAX_REQUEST_BYTES", str(max_request_bytes))
    token = "pcb_" + secrets.token_urlsafe(18)
    stub = StubAccess.with_one_builder(token)
    keys = {name: "sk-fake-" + secrets.token_hex(12) for name in ("key-a", "key-b")}
    credential_ids = {name: uuid.uuid4() for name in keys}
    resolver = StaticCredentialResolver({credential_ids[n]: keys[n] for n in keys})
    fake_apps = {name: anthropic_upstream.create_app(name, keys[name]) for name in keys}
    mounts: dict[str, httpx.AsyncBaseTransport] = {
        f"http://{name}.test": httpx.ASGITransport(app=fake_app)
        for name, fake_app in fake_apps.items()
    }
    mounts.update(extra_mounts or {})
    upstreams = list(
        specs(credential_ids)
        if specs is not None
        else two_key_pool(credential_ids, same_tier=same_tier)
    )
    usage = MemoryUsageSink()
    health = MemoryHealthStore()
    app = create_app(
        access=access or standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=StaticUpstreamSource(upstreams),
        credentials=resolver,
        policies=StaticPolicySource(policy or RoutingPolicy()),
        usage=usage,
        health=health,
        http_client=lambda: httpx.AsyncClient(mounts=mounts, timeout=10),
        quotas=quotas(stub) if quotas is not None else None,
        quota_store=quota_store,
    )
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway.test") as client:
            yield Harness(
                app=app,
                client=client,
                stub=stub,
                token=token,
                fakes={n: a.state.fake for n, a in fake_apps.items()},
                keys=keys,
                usage=usage,
                health=health,
                specs=upstreams,
            )


@pytest.fixture
async def gw() -> AsyncIterator[Harness]:
    async with gateway() as harness:
        yield harness
