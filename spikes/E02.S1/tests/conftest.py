from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway.app import create_app
from gateway.auth import hash_token
from gateway.config import Capabilities, GatewayConfig, Policy, UpstreamConfig
from mocks import anthropic_mock, openai_mock


def write_state(path: Path, pepper: str, token: str, **team_overrides: Any) -> None:
    now = datetime.now(UTC)
    team = {"name": "Team Lumen", "event": "ev1", "approved": True, "suspended": False, "quota_tokens": 1_000_000}
    team.update(team_overrides.pop("team", {}))
    event = {"name": "Demo Hack", "window_start": (now - timedelta(hours=1)).isoformat(), "window_end": (now + timedelta(hours=5)).isoformat(), "closed": False}
    event.update(team_overrides.pop("event", {}))
    builder = {"id": "b1", "team": "t1", "active": True, "token_hmac": hash_token(pepper, token)}
    builder.update(team_overrides.pop("builder", {}))
    path.write_text(json.dumps({"events": {"ev1": event}, "teams": {"t1": team}, "builders": [builder]}))


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.secrets = tmp / "secrets"
        self.secrets.mkdir()
        self.pepper = secrets.token_hex(16)
        (self.secrets / "builder_token_pepper").write_text(self.pepper)
        for name in ("key_a", "key_b", "oai_key"):
            (self.secrets / name).write_text(secrets.token_hex(12))
        self.token = "pcb_" + secrets.token_hex(12)
        self.state = tmp / "state.json"
        write_state(self.state, self.pepper, self.token)
        self.usage = tmp / "usage.jsonl"
        self.mock_a = anthropic_mock.create_app("key-a", self.secrets / "key_a", tmp / "a.jsonl")
        self.mock_b = anthropic_mock.create_app("key-b", self.secrets / "key_b", tmp / "b.jsonl")
        self.mock_oai = openai_mock.create_app("oss", self.secrets / "oai_key", tmp / "oai.jsonl")

    def config(self, tiers: list[list[str]] | None = None, **kw: Any) -> GatewayConfig:
        ups = [
            UpstreamConfig(id="key-a", type="anthropic", base_url="http://key-a", credential_ref="key_a"),
            UpstreamConfig(id="key-b", type="anthropic", base_url="http://key-b", credential_ref="key_b"),
            UpstreamConfig(id="oss", type="openai_translate", base_url="http://oss/v1", credential_ref="oai_key", model_map={"*": "mock-oss-coder"}),
            UpstreamConfig(id="no-tools", type="openai_translate", base_url="http://oss/v1", credential_ref="oai_key", capabilities=Capabilities(tool_use=False)),
        ]
        return GatewayConfig(
            secrets_dir=self.secrets, state_file=self.state, usage_log=self.usage, upstreams=ups,
            policy=Policy(tiers=tiers or [["key-a"], ["key-b"]], allowed_models=["claude-*"], default_model="claude-sonnet-x", cooldown_seconds=30), **kw,
        )

    def client(self, cfg: GatewayConfig) -> TestClient:
        mounts = {
            "http://key-a": httpx.ASGITransport(self.mock_a, raise_app_exceptions=False),  # a mock crash = a cut connection
            "http://key-b": httpx.ASGITransport(self.mock_b),
            "http://oss": httpx.ASGITransport(self.mock_oai),
        }
        app = create_app(cfg, client_factory=lambda: httpx.AsyncClient(mounts=mounts))
        return TestClient(app)

    def auth(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self.token}", "anthropic-version": "2023-06-01"}


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


WRITE_TOOL = {"name": "Write", "description": "write a file", "input_schema": {"type": "object", "properties": {"file_path": {"type": "string"}, "content": {"type": "string"}}}}


def msg_body(text: str, stream: bool = True, tools: bool = True, model: str = "claude-sonnet-x") -> dict[str, Any]:
    body: dict[str, Any] = {"model": model, "max_tokens": 1024, "stream": stream, "messages": [{"role": "user", "content": [{"type": "text", "text": text}]}]}
    if tools:
        body["tools"] = [WRITE_TOOL]
    return body
