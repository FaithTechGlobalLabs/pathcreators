"""Fixtures and helpers shared by the alert tests (E12.S3): an approved team whose AI window is
open, its manager, Daniel's real builder token, and ways to push the team's usage around."""

from __future__ import annotations

import base64
import json
import os
import secrets
import threading
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators import outbox
from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_device_flow import Clock, approved_team, sign_in_creator
from tests.db.test_team_approval import SAM, manager_of
from tests.db.test_teams_api import DANIEL, People, start_event_now

PEPPER = secrets.token_urlsafe(32)  # generated per run, never a fixed value


@pytest.fixture
async def auth(
    migrated_database_url: str,
    app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    isolated_settings: Path,
) -> AsyncIterator[AuthHarness]:
    """The API on the test database, with a builder-token pepper and a credential master key
    generated for this run."""
    (isolated_settings / "credentials_master_key").write_text(
        base64.b64encode(os.urandom(32)).decode()
    )
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", PEPPER)
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness
    await outbox.stop_scheduled_retry()


def database(auth: AuthHarness) -> Database:
    db: Database = auth.app.state.database
    return db


@dataclass
class LiveTeam:
    event_id: uuid.UUID
    team_id: uuid.UUID
    manager: AuthHarness
    daniel: AuthHarness
    token: str
    token_id: uuid.UUID
    daniel_id: uuid.UUID


async def live_team(auth: AuthHarness, people: People, clock: Clock) -> LiveTeam:
    """Daniel builds on Lena's approved team; the AI window is open; Sam manages the event;
    Daniel has signed in with Creator."""
    event_id, team_id = await approved_team(auth, people)
    await start_event_now(auth, event_id)
    sam = await manager_of(auth, people, event_id, SAM)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
    await outbox.drain(database(auth))  # quotas and the environment, from team.approved
    async with database(auth).session() as db:
        row = (
            await db.execute(
                text("SELECT id, user_id FROM builder_tokens WHERE team_id = :t"),
                {"t": uuid.UUID(team_id)},
            )
        ).one()
    return LiveTeam(
        event_id=uuid.UUID(event_id),
        team_id=uuid.UUID(team_id),
        manager=sam,
        daniel=daniel,
        token=token,
        token_id=row.id,
        daniel_id=row.user_id,
    )


async def use_quota(auth: AuthHarness, team_id: uuid.UUID, percent: int) -> None:
    """Set the team's AI spend to ``percent`` of its budget (as the metering writer would),
    rounded up to the micro-dollar: budgets are the cap minus fixed costs (E13.S3), rarely a
    round number, and flooring would leave the team a hair under ``percent``."""
    async with database(auth).session() as db:
        result = await db.execute(
            text(
                "UPDATE team_quotas SET used_micros = (budget_micros * :p + 99) / 100"
                " WHERE team_id = :t AND service = 'ai'"
            ),
            {"p": percent, "t": team_id},
        )
        assert result.rowcount == 1, "the approval created the team's AI quota"  # type: ignore[attr-defined]
        await db.commit()


class WebhookReceiver:
    """A local stand-in for a Slack incoming webhook: records each JSON body it is sent."""

    def __init__(self, status: int = 200) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.status = status
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                receiver.bodies.append(json.loads(self.rfile.read(length) or b"{}"))
                self.send_response(receiver.status)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args: Any) -> None:
                return None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)  # a free port, always
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        host, port = self.server.server_address[:2]
        self.url = f"http://{host!s}:{port}/services/T0/B0/{secrets.token_hex(8)}"

    def __enter__(self) -> WebhookReceiver:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def webhook() -> Iterator[WebhookReceiver]:
    with WebhookReceiver() as receiver:
        yield receiver
