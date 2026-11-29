"""An in-process gateway over one fake upstream of every kind (E06.S7).

``key-a`` / ``key-b``: the fake Anthropic API (two pool keys); ``bedrock-1``: fake Bedrock
(SigV4 verified); ``vertex-1``: fake Vertex AI with its Google token endpoint (google-auth
really mints a token from a throwaway service-account key); ``oss-1``: a fake
OpenAI-compatible provider (translation). Credentials are generated per run.

The upstream list, the policy and the routing version are mutable, like an admin's changes.
"""

from __future__ import annotations

import json
import os
import secrets
import uuid
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any

import httpx2 as httpx
from asgi_lifespan import LifespanManager
from fastapi import FastAPI

from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.domain.upstreams.spec import Capabilities
from pathcreators.gateway.access.pipeline import standard_pipeline
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.app import create_app
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.health import MemoryHealthStore
from pathcreators.gateway.providers.policy import Clearance, RoutingPolicy, StaticPolicySource
from pathcreators.gateway.providers.routing import MemoryRoutingVersion
from pathcreators.settings import get_settings
from tests.gateway.conftest import MemoryUsageSink
from tests.gateway.fakes import (
    anthropic_upstream,
    bedrock_upstream,
    openai_upstream,
    vertex_upstream,
)

BEDROCK_MODEL = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
VERTEX_MODEL = "claude-sonnet-4-5@20250929"
OSS_MODEL = "fake-coder"


@dataclass
class Fleet:
    app: FastAPI
    client: httpx.AsyncClient
    token: str
    usage: MemoryUsageSink
    health: MemoryHealthStore
    upstreams: StaticUpstreamSource
    policies: StaticPolicySource
    version: MemoryRoutingVersion
    specs: dict[str, UpstreamSpec]
    anthropic: dict[str, anthropic_upstream.FakeState]
    bedrock: bedrock_upstream.BedrockFake
    vertex: vertex_upstream.VertexFake
    oss: anthropic_upstream.FakeState
    secrets_seen: list[str] = field(default_factory=list)

    def auth(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self.token}", "anthropic-version": "2023-06-01"}

    async def post(self, body: dict[str, Any], path: str = "/v1/messages") -> httpx.Response:
        return await self.client.post(path, json=body, headers=self.auth())

    async def use(self, *tiers: Sequence[str], **policy: Any) -> None:
        """Route through these upstreams, tier by tier (all types allowed and cleared)."""
        names = [n for tier in tiers for n in tier]
        self.upstreams.specs = [replace(self.specs[n], enabled=True) for n in names]
        self.policies.policy = RoutingPolicy(
            tiers=tuple(tuple(t) for t in tiers),
            allowed_types=frozenset(UpstreamType),
            cleared_providers={
                n: Clearance(self.specs[n].fingerprint(), frozenset({OSS_MODEL}))
                for n in names
                if n == "oss-1"
            },
            **policy,
        )
        await self.version.bump()

    async def disable(self, name: str) -> None:
        self.upstreams.specs = [
            replace(s, enabled=False) if s.name == name else s for s in self.upstreams.specs
        ]
        await self.version.bump()

    def served(self) -> list[str]:
        return [r.upstream for r in self.usage.records if r.route == "/v1/messages"]


def fleet_specs(ids: dict[str, uuid.UUID]) -> dict[str, UpstreamSpec]:
    return {
        "key-a": UpstreamSpec(
            name="key-a",
            type=UpstreamType.ANTHROPIC_API,
            base_url="http://key-a.test",
            credential_id=ids["key-a"],
        ),
        "key-b": UpstreamSpec(
            name="key-b",
            type=UpstreamType.ANTHROPIC_API,
            base_url="http://key-b.test",
            credential_id=ids["key-b"],
        ),
        "bedrock-1": UpstreamSpec(
            name="bedrock-1",
            type=UpstreamType.CLOUD_CLAUDE,
            base_url="http://bedrock-1.test",
            credential_id=ids["bedrock-1"],
            model_map={"*": BEDROCK_MODEL},
            settings={"provider": "bedrock", "region": "us-east-1"},
        ),
        "vertex-1": UpstreamSpec(
            name="vertex-1",
            type=UpstreamType.CLOUD_CLAUDE,
            base_url="http://vertex-1.test",
            credential_id=ids["vertex-1"],
            model_map={"*": VERTEX_MODEL},
            settings={"provider": "vertex", "region": "us-east5", "project": "pc-test"},
        ),
        "oss-1": UpstreamSpec(
            name="oss-1",
            type=UpstreamType.OTHER_PROVIDER,
            base_url="http://oss-1.test/v1",
            credential_id=ids["oss-1"],
            model_map={"*": OSS_MODEL},
            capabilities=Capabilities(context_tokens=128_000, max_output_tokens=8192),
            settings={"provider": "openai"},
        ),
    }


@dataclass
class World:
    """The fakes, their throwaway credentials and an HTTP client factory that reaches them."""

    specs: dict[str, UpstreamSpec]
    credentials: StaticCredentialResolver
    mounts: dict[str, httpx.AsyncBaseTransport]
    anthropic: dict[str, anthropic_upstream.FakeState]
    bedrock: bedrock_upstream.BedrockFake
    vertex: vertex_upstream.VertexFake
    oss: anthropic_upstream.FakeState
    secrets: list[str]

    def http_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(mounts=self.mounts, timeout=10)


def make_world() -> World:
    names = ("key-a", "key-b", "bedrock-1", "vertex-1", "oss-1")
    ids = {n: uuid.uuid4() for n in names}
    anthropic_keys = {n: "sk-fake-" + secrets.token_hex(12) for n in ("key-a", "key-b")}
    bedrock_cred = json.dumps(
        {
            "access_key_id": "AKIA" + secrets.token_hex(8).upper(),
            "secret_access_key": secrets.token_urlsafe(30),
        }
    )
    sa_json, public_pem = vertex_upstream.service_account_key("http://vertex-1.test/token")
    oss_key = "sk-oss-" + secrets.token_hex(12)
    values = {
        ids["key-a"]: anthropic_keys["key-a"],
        ids["key-b"]: anthropic_keys["key-b"],
        ids["bedrock-1"]: bedrock_cred,
        ids["vertex-1"]: sa_json,
        ids["oss-1"]: oss_key,
    }
    anthropic_apps = {
        n: anthropic_upstream.create_app(n, anthropic_keys[n]) for n in ("key-a", "key-b")
    }
    bedrock = bedrock_upstream.BedrockFake.from_credential(bedrock_cred, "bedrock-1")
    vertex = vertex_upstream.VertexFake(public_key=public_pem)
    vertex.state.name = "vertex-1"
    oss_app = openai_upstream.create_app("oss-1", oss_key)
    mounts: dict[str, httpx.AsyncBaseTransport] = {
        "http://key-a.test": httpx.ASGITransport(app=anthropic_apps["key-a"]),
        "http://key-b.test": httpx.ASGITransport(app=anthropic_apps["key-b"]),
        "http://bedrock-1.test": httpx.ASGITransport(app=bedrock_upstream.create_app(bedrock)),
        "http://vertex-1.test": httpx.ASGITransport(app=vertex_upstream.create_app(vertex)),
        "http://oss-1.test": httpx.ASGITransport(app=oss_app),
    }
    return World(
        specs=fleet_specs(ids),
        credentials=StaticCredentialResolver(values),
        mounts=mounts,
        anthropic={n: a.state.fake for n, a in anthropic_apps.items()},
        bedrock=bedrock,
        vertex=vertex,
        oss=oss_app.state.fake,
        secrets=[*anthropic_keys.values(), bedrock_cred, sa_json, oss_key],
    )


@asynccontextmanager
async def fleet(first: Sequence[str] = ("key-a",), *rest: Sequence[str]) -> AsyncIterator[Fleet]:
    token = "pcb_" + secrets.token_urlsafe(18)
    stub = StubAccess.with_one_builder(token)
    world = make_world()
    specs = world.specs
    upstreams = StaticUpstreamSource([])
    policies = StaticPolicySource(RoutingPolicy())
    version = MemoryRoutingVersion()
    usage = MemoryUsageSink()
    health = MemoryHealthStore()

    # Check the routing version on every request (1 s in production), so a test sees an
    # admin's change on the very next request.
    os.environ["PATHCREATORS_GATEWAY_ROUTING_CHECK_SECONDS"] = "0.001"
    os.environ["PATHCREATORS_GATEWAY_HEALTH_PROBE_SECONDS"] = "0"
    get_settings.cache_clear()
    app = create_app(
        access=standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub),
        upstreams=upstreams,
        credentials=world.credentials,
        policies=policies,
        usage=usage,
        health=health,
        http_client=world.http_client,
        routing_version=version,
    )
    del os.environ["PATHCREATORS_GATEWAY_ROUTING_CHECK_SECONDS"]
    del os.environ["PATHCREATORS_GATEWAY_HEALTH_PROBE_SECONDS"]
    async with LifespanManager(app) as manager:
        transport = httpx.ASGITransport(app=manager.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway.test") as client:
            f = Fleet(
                app=app,
                client=client,
                token=token,
                usage=usage,
                health=health,
                upstreams=upstreams,
                policies=policies,
                version=version,
                specs=specs,
                anthropic=world.anthropic,
                bedrock=world.bedrock,
                vertex=world.vertex,
                oss=world.oss,
                secrets_seen=world.secrets,
            )
            await f.use(first, *rest)
            yield f
