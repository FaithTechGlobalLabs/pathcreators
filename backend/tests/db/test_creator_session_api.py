"""``/api/creator/session`` and the FaithTech plugin channel, on a real database as the app
role (E06.S6; CRT-01 … CRT-03, CRT-06).

The end-to-end demo with the real ``creator`` and ``claude`` is
``test_creator_terminal_demo.py``.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from httpx2 import AsyncClient
from sqlalchemy import text

from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import (
    Clock,
    approved_team,
    auth,
    clock,
    set_window,
    sign_in_creator,
)
from tests.db.test_teams_api import DANIEL, People, _db, people

__all__ = ["auth", "clock", "people"]


@pytest.fixture
def channel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A plugin channel with two versions (the signature itself is checked by Creator)."""
    folder = tmp_path / "plugin-channel"
    folder.mkdir()
    lines = ["version 1.1.0"]
    for version in ("1.0.0", "1.1.0"):
        name = f"faithtech-plugin_{version}.tar.gz"
        data = f"bundle {version}".encode()
        (folder / name).write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
    (folder / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    (folder / "SHA256SUMS.sig").write_bytes(b"signature")
    (folder / "not-listed.txt").write_text("secret-ish")
    monkeypatch.setenv("PATHCREATORS_CREATOR_PLUGIN_DIR", str(folder))
    get_settings.cache_clear()
    yield folder
    get_settings.cache_clear()


async def _token(auth: AuthHarness, people: People, clock: Clock) -> tuple[str, str, str]:
    event_id, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        issued = await sign_in_creator(terminal.client, daniel, team_id, clock)
    return event_id, team_id, str(issued["access_token"])


async def session(client: AsyncClient, token: str | None) -> tuple[int, dict, dict[str, str]]:  # type: ignore[type-arg]
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = await client.get("/api/creator/session", headers=headers)
    return response.status_code, response.json(), dict(response.headers)


async def test_session_status_for_the_banner_status_line_and_hooks(
    auth: AuthHarness, people: People, clock: Clock, channel: Path
) -> None:
    event_id, team_id, token = await _token(auth, people, clock)
    await set_window(auth, event_id, timedelta(hours=3))
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "INSERT INTO intakes (id, membership_id, skill_level) SELECT :id, m.id,"
                " 'experienced' FROM memberships m JOIN users u ON u.id = m.user_id"
                " WHERE m.team_id = :t AND u.email = :e"
            ),
            {"id": uuid.uuid4(), "t": uuid.UUID(team_id), "e": DANIEL},
        )
        await db.execute(
            text("INSERT INTO team_projects (team_id, summary) VALUES (:t, :s)"),
            {"t": uuid.UUID(team_id), "s": "  A wall of   prayer requests.  " + "x" * 400},
        )
        await db.commit()

    async with auth.from_ip("192.0.2.10") as terminal:
        code, body, headers = await session(terminal.client, token)
    assert code == 200, body
    assert headers["cache-control"] == "private, max-age=60"
    assert body["team"]["id"] == team_id
    assert body["team"]["name"] == "Lamplight"
    assert body["event"]["id"] == event_id
    assert body["event"]["name"] == "Build Night Beirut"
    assert body["window"]["state"] == "open"
    assert body["window"]["seconds_left"] > 0
    assert body["window"]["opens_in_seconds"] == 0
    assert body["ai_access"] is True
    assert body["ai"]["status"] in ("ok", "not_set_up")
    assert body["skill_level"] == "experienced"
    assert body["project_summary"].startswith("A wall of prayer requests. xxx")
    assert len(body["project_summary"]) == 280
    assert body["project_summary"].endswith("…")
    assert body["repository"] is None
    assert body["deploy"] == {
        "state": "never_deployed", "app_url": None, "finished_at": None, "live_sha": None,
    }  # fmt: skip
    assert body["team_page_url"].endswith(f"/teams/{team_id}")
    assert body["max_age_seconds"] == 60
    # No pin: the version the channel signs as current.
    plugin = body["plugin"]
    assert plugin["version"] == "1.1.0"
    assert plugin["event_pinned"] is False
    assert plugin["file"] == "faithtech-plugin_1.1.0.tar.gz"
    assert plugin["url"].endswith("/api/creator/plugin/download/faithtech-plugin_1.1.0.tar.gz")
    assert plugin["sha256"] == hashlib.sha256(b"bundle 1.1.0").hexdigest()


async def test_the_event_pin_wins_and_a_missing_version_is_none(
    auth: AuthHarness, people: People, clock: Clock, channel: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_id, _, token = await _token(auth, people, clock)
    monkeypatch.setenv("PATHCREATORS_CREATOR_PLUGIN_VERSION", "1.1.0")
    monkeypatch.setenv("PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS", f'{{"{event_id}": "1.0.0"}}')
    get_settings.cache_clear()
    async with auth.from_ip("192.0.2.10") as terminal:
        _, body, _ = await session(terminal.client, token)
        assert body["plugin"]["version"] == "1.0.0"
        assert body["plugin"]["event_pinned"] is True
        monkeypatch.setenv("PATHCREATORS_CREATOR_PLUGIN_EVENT_PINS", f'{{"{event_id}": "9.9.9"}}')
        get_settings.cache_clear()
        _, body, _ = await session(terminal.client, token)
        assert body["plugin"] is None  # pinned to a version the channel doesn't hold
        # New installs (public) get the global version.
        release = (await terminal.client.get("/api/creator/plugin")).json()
        assert release["available"] is True
        assert release["version"] == "1.1.0"


async def test_window_states(auth: AuthHarness, people: People, clock: Clock) -> None:
    event_id, _, token = await _token(auth, people, clock)
    async with auth.from_ip("192.0.2.10") as terminal:
        _, body, _ = await session(terminal.client, token)
        assert body["window"]["state"] == "not_open"  # the test event opens later
        assert body["window"]["opens_in_seconds"] > 0
        assert body["window"]["seconds_left"] > 0
        await set_window(auth, event_id, timedelta(minutes=-10))  # closed; tokens have 1 h grace
        code, body, _ = await session(terminal.client, token)
    assert code == 200, body
    assert body["window"] == {"state": "closed", "seconds_left": 0, "opens_in_seconds": 0}
    assert body["plugin"] is None or body["plugin"]["version"]  # whatever the dev folder holds


async def test_without_a_valid_token_it_is_401(auth: AuthHarness) -> None:
    async with auth.from_ip("192.0.2.10") as terminal:
        for token in (None, "pcb_not-a-real-token", "garbage"):
            code, body, headers = await session(terminal.client, token)
            assert code == 401
            assert body["detail"]["code"] == "not_signed_in"
            assert headers["cache-control"] == "no-store"


async def test_the_channel_serves_only_listed_files(auth: AuthHarness, channel: Path) -> None:
    async with auth.from_ip("192.0.2.10") as terminal:
        client = terminal.client
        got = await client.get("/api/creator/plugin/download/faithtech-plugin_1.0.0.tar.gz")
        assert got.status_code == 200
        assert got.content == b"bundle 1.0.0"
        assert got.headers["x-content-type-options"] == "nosniff"
        assert (await client.get("/api/creator/plugin/download/SHA256SUMS")).text.startswith(
            "version 1.1.0"
        )
        assert (await client.get("/api/creator/plugin/download/SHA256SUMS.sig")).status_code == 200
        for name in ("not-listed.txt", "faithtech-plugin_2.0.0.tar.gz", "..%2Fsecrets"):
            response = await client.get(f"/api/creator/plugin/download/{name}")
            assert response.status_code == 404, name


async def test_no_channel_means_no_plugin(
    auth: AuthHarness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_CREATOR_PLUGIN_DIR", str(tmp_path / "missing"))
    get_settings.cache_clear()
    async with auth.from_ip("192.0.2.10") as terminal:
        assert (await terminal.client.get("/api/creator/plugin")).json() == {
            "available": False,
            "version": None,
            "file": None,
            "sha256": None,
        }
        response = await terminal.client.get("/api/creator/plugin/download/SHA256SUMS")
        assert response.status_code == 404
