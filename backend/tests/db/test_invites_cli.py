"""``python -m pathcreators.domain.users invite``: links for staging, made with kubectl exec."""

from __future__ import annotations

import asyncio
import re
import secrets
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from pathcreators.domain.users.cli import main
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._events_support import insert_event

URL = re.compile(r"^http://127\.0\.0\.1:5173/invite#token=([A-Za-z0-9_\-]{43})$", re.MULTILINE)
PASSWORD = "lamp river orange kite"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    # The command and the API must hash tokens with the same secret, as they do on a pod.
    monkeypatch.setenv("PATHCREATORS_MAGIC_LINK_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        await harness.refresh_csrf()
        yield harness


async def _cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = await asyncio.to_thread(main, ["invite", *argv])
    return code, capsys.readouterr().out


async def _accept(auth: AuthHarness, token: str, email: str | None) -> int:
    async with auth.from_ip("203.0.113.40") as browser:
        response = await browser.post(
            "/api/auth/invite/accept",
            {"token": token, "name": "Someone", "email": email, "password": PASSWORD},
        )
        return response.status_code


async def test_it_prints_links_that_work_once(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str], engine: AsyncEngine
) -> None:
    code, out = await _cli(capsys, "--role", "participant", "--count", "3", "--days", "2")
    assert code == 0, out
    tokens = URL.findall(out)
    assert len(tokens) == 3
    assert "shown only now" in out
    assert "3 setup links (participant, no particular event)" in out
    assert await _accept(auth, tokens[0], "one@example.org") == 200
    assert await _accept(auth, tokens[0], "two@example.org") == 404
    assert await _accept(auth, tokens[1], "two@example.org") == 200
    async with engine.connect() as conn:
        made_by = (
            (
                await conn.execute(
                    text(
                        "SELECT DISTINCT actor_name FROM audit_events "
                        "WHERE action = 'invite.created' AND actor_type = 'system'"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert "admin-command" in made_by


async def test_a_locked_event_manager_link(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str]
) -> None:
    async with auth.app.state.database.session() as db:
        event = await insert_event(db)
        await db.commit()
    code, out = await _cli(
        capsys, "--role", "event-manager", "--event", str(event), "--email", "Sam@Example.org"
    )
    assert code == 0, out
    assert f"(event-manager, event {event}), each only for sam@example.org" in out
    (token,) = URL.findall(out)
    assert await _accept(auth, token, "someone@example.org") == 422
    async with auth.from_ip("203.0.113.41") as sam:
        ok = await sam.post(
            "/api/auth/invite/accept",
            {"token": token, "name": "Sam", "password": PASSWORD},
        )
        assert ok.status_code == 200
        assert ok.json()["user"]["event_roles"] == [
            {"event_id": str(event), "role": "event-manager"}
        ]


async def test_a_reset_link_for_an_existing_account(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str]
) -> None:
    await auth.sign_in("maya@example.org")
    code, out = await _cli(capsys, "--reset", "--email", "maya@example.org")
    assert code == 0, out
    assert "Reset link for maya@example.org" in out
    (token,) = URL.findall(out)
    async with auth.from_ip("203.0.113.42") as maya:
        ok = await maya.post("/api/auth/invite/accept", {"token": token, "password": PASSWORD})
        assert ok.status_code == 200
        assert ok.json()["user"]["email"] == "maya@example.org"


async def test_it_explains_what_it_cant_do(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = await _cli(capsys, "--reset", "--email", "nobody@example.org")
    assert code == 2
    assert "no account for that address" in out
    code, out = await _cli(capsys, "--reset")
    assert code == 2
    assert "needs --email" in out
    code, out = await _cli(capsys, "--count", "2", "--email", "x@example.org")
    assert code == 2
    assert "one at a time" in out
    code, out = await _cli(capsys, "--role", "event-manager")
    assert code == 2
    assert "Lock an event-manager link" in out
    code, out = await _cli(capsys, "--event", str(uuid.uuid4()))
    assert code == 2
    assert "can't find that event" in out
    await auth.sign_in("maya@example.org")
    code, out = await _cli(capsys, "--email", "maya@example.org")
    assert code == 2
    assert "already has an account" in out
    assert URL.findall(out) == []


def test_admin_is_not_a_choice(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["invite", "--role", "admin"])
    assert "invalid choice: 'admin'" in capsys.readouterr().err
