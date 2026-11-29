"""Creator sign-in (RFC 8628 device flow) and builder tokens on a real database, as the
least-privilege app role (E06.S1).

The story demo, server side, is ``test_demo_builder_signs_in_from_the_terminal``: Creator asks
for a code, the builder approves it in a signed-in browser, Creator collects a token, and
``/api/creator/me`` shows the team. The terminal + browser version is
``cli/release/demo.sh`` (Playwright: ``frontend/e2e/creator-demo.spec.ts``).
"""

from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.gateway.access.pipeline import ExpiredToken, TokenClaims
from pathcreators.security.device import router as device_router
from pathcreators.security.device.lookup import BuilderTokenVerifier, builder_token_verifier
from pathcreators.security.device.models import BuilderToken, DeviceAuthorization
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.security.device.tokens import token_digest
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_team_approval import manager_of, team_with_builder
from tests.db.test_teams_api import (
    DANIEL,
    LEADER,
    MAYA,
    People,
    _db,
    accept,
    join_link,
    ok,
    people,
    problem,
    send,
)

__all__ = ["people"]

GRANT = "urn:ietf:params:oauth:grant-type:device_code"
PEPPER = secrets.token_urlsafe(32)  # generated per run, never a fixed value


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", PEPPER)
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness
    await outbox.stop_scheduled_retry()


class Clock:
    """The device router's clock, moved by hand."""

    def __init__(self) -> None:
        self.offset = timedelta()

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def advance(self, seconds: float) -> None:
        self.offset += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(device_router, "utcnow", c)
    return c


# --- helpers -------------------------------------------------------------------------------


async def start(client: AsyncClient, **extra: str) -> dict[str, Any]:
    response = await client.post(
        "/api/creator/device/code",
        data={"client_id": "creator", "client_name": "Creator 0.1.0 on Linux (amd64)", **extra},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    return body


async def poll(client: AsyncClient, device_code: str, client_id: str = "creator") -> Response:
    return await client.post(
        "/api/creator/device/token",
        data={"grant_type": GRANT, "device_code": device_code, "client_id": client_id},
    )


def oauth_error(response: Response) -> str:
    assert response.status_code in (400, 401, 429, 503), response.text
    assert response.headers["cache-control"] == "no-store"
    return str(response.json()["error"])


async def approved_team(auth: AuthHarness, people: People) -> tuple[str, str]:
    """Daniel is a builder on Lena's team, and the event manager approved it."""
    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    return event_id, team_id


async def sign_in_creator(
    creator: AsyncClient, browser: AuthHarness, team_id: str, clock: Clock
) -> dict[str, Any]:
    """The whole flow: code, approve in the browser, collect the token."""
    started = await start(creator, device_name="daniels-laptop")
    await ok(browser, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]})
    await ok(
        browser,
        "POST",
        "/api/creator/device/approve",
        {"user_code": started["user_code"], "team_id": team_id},
    )
    clock.advance(started["interval"])
    response = await poll(creator, started["device_code"])
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def me(creator: AsyncClient, token: str) -> Response:
    return await creator.get("/api/creator/me", headers={"Authorization": f"Bearer {token}"})


async def token_rows(auth: AuthHarness) -> list[BuilderToken]:
    async with (await _db(auth)).session() as db:
        return list(
            (await db.execute(select(BuilderToken).order_by(BuilderToken.created_at))).scalars()
        )


# --- the demo ------------------------------------------------------------------------------


async def test_demo_builder_signs_in_from_the_terminal(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)

    async with auth.from_ip("192.0.2.10") as terminal:
        creator = terminal.client
        started = await start(creator, device_name="daniels-laptop")
        assert started["verification_uri"] == "http://127.0.0.1:5173/device"
        assert started["verification_uri_complete"] == (
            f"http://127.0.0.1:5173/device#code={started['user_code']}"
        )
        assert started["expires_in"] == 600
        assert started["interval"] == 5
        assert len(started["user_code"]) == 9
        assert started["user_code"][4] == "-"

        # Creator polls while the builder hasn't approved yet.
        assert oauth_error(await poll(creator, started["device_code"])) == "authorization_pending"

        # The approval page shows who is asking, the code, and the team.
        shown = await ok(
            daniel,
            "POST",
            "/api/creator/device/lookup",
            {"user_code": started["user_code"].lower()},
        )
        assert shown["user_code"] == started["user_code"]
        assert shown["client_name"] == "Creator 0.1.0 on Linux (amd64)"
        assert shown["device_name"] == "daniels-laptop"
        assert shown["same_network"] is False  # the terminal is on another network
        [team] = shown["teams"]
        assert (team["team_id"], team["team_name"], team["event_name"]) == (
            team_id,
            "Lamplight",
            "Build Night Beirut",
        )
        assert shown["blocked"] == []
        # The token can't outlive the event's window close plus the grace period (1 hour).
        closes = datetime.fromisoformat(team["window_closes_at"])
        assert datetime.fromisoformat(team["access_ends_at"]) == closes + timedelta(hours=1)

        decided = await ok(
            daniel,
            "POST",
            "/api/creator/device/approve",
            {"user_code": started["user_code"], "team_id": team_id},
        )
        assert decided == {
            "status": "approved",
            "team_name": "Lamplight",
            "event_name": "Build Night Beirut",
        }

        clock.advance(5)
        response = await poll(creator, started["device_code"])
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        issued = response.json()
        token = issued["access_token"]
        assert token.startswith("pcb_")
        assert len(token) == 47
        assert issued["token_type"] == "Bearer"
        assert issued["team"]["name"] == "Lamplight"
        assert issued["event"]["id"] == event_id
        assert datetime.fromisoformat(issued["access_ends_at"]) == closes + timedelta(hours=1)
        # The hard cap: a day after the event ends (the event ends after its window closes).
        hard_cap = datetime.fromisoformat(issued["expires_at"])
        assert hard_cap > closes + timedelta(hours=1)
        assert hard_cap - closes >= timedelta(days=1)

        # The device code works once.
        clock.advance(5)
        assert oauth_error(await poll(creator, started["device_code"])) == "invalid_grant"

        # `creator whoami`.
        who = await me(creator, token)
        assert who.status_code == 200, who.text
        body = who.json()
        assert body["builder"]["display_name"] == "Daniel"
        assert body["team"] == {"id": team_id, "name": "Lamplight", "status": "approved"}
        assert body["event"]["name"] == "Build Night Beirut"
        assert body["ai_access"] is True
        assert body["device_name"] == "daniels-laptop"

    # Stored hashed and peppered, scoped to builder + team + event.
    [row] = await token_rows(auth)
    assert row.token_hash == token_digest(PEPPER.encode(), token)
    assert token.encode() not in row.token_hash
    assert (str(row.team_id), str(row.event_id), row.user_id) == (
        team_id,
        event_id,
        uuid.UUID(body["builder"]["id"]),
    )
    async with (await _db(auth)).session() as db:
        dumped = (
            await db.execute(text("SELECT row_to_json(t)::text FROM builder_tokens t"))
        ).scalar()
        flows = (
            (await db.execute(text("SELECT row_to_json(d)::text FROM device_authorizations d")))
            .scalars()
            .all()
        )
    assert token not in str(dumped)
    assert started["device_code"] not in " ".join(flows)
    assert started["user_code"].replace("-", "") not in " ".join(flows)

    # Audited: approval and issue, with no token in the details.
    async with (await _db(auth)).session() as db:
        actions = (
            await db.execute(
                text(
                    "SELECT action, details::text FROM audit_events WHERE team_id = :t ORDER BY seq"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).all()
    names = [a for a, _ in actions]
    assert "creator_sign_in.approved" in names
    assert "builder_token.issued" in names
    assert all(token not in d for _, d in actions)

    # The gateway's lookup agrees, and `creator logout` revokes it.
    verifier = builder_token_verifier((await _db(auth)).session)
    claims = await verifier.verify(token)
    assert isinstance(claims, TokenClaims)
    assert (str(claims.team_id), str(claims.event_id), claims.token_id) == (
        team_id,
        event_id,
        row.id,
    )
    async with auth.from_ip("192.0.2.10") as terminal:
        out = await terminal.client.post(
            "/api/creator/logout", headers={"Authorization": f"Bearer {token}"}
        )
        assert out.status_code == 204
        assert (await me(terminal.client, token)).status_code == 401
    verifier.forget()
    assert await verifier.verify(token) is None
    [row] = await token_rows(auth)
    assert row.revoked_reason == "signed_out"


# --- polling rules -------------------------------------------------------------------------


async def test_polling_too_fast_slows_down_and_codes_expire(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    await approved_team(auth, people)
    creator = (await people(MAYA)).client
    started = await start(creator)
    code = started["device_code"]
    assert oauth_error(await poll(creator, code)) == "authorization_pending"
    assert oauth_error(await poll(creator, code)) == "slow_down"  # straight away
    async with (await _db(auth)).session() as db:
        interval = (await db.execute(select(DeviceAuthorization.interval_seconds))).scalar_one()
    assert interval == 10
    clock.advance(6)
    assert oauth_error(await poll(creator, code)) == "slow_down"  # 6 s < the new 10 s: now 15
    clock.advance(16)
    assert oauth_error(await poll(creator, code)) == "authorization_pending"

    clock.advance(600)
    assert oauth_error(await poll(creator, code)) == "expired_token"
    assert oauth_error(await poll(creator, "not-a-real-code")) == "invalid_grant"
    assert oauth_error(await poll(creator, code, client_id="someone-else")) == "invalid_client"
    bad_grant = await creator.post(
        "/api/creator/device/token", data={"grant_type": "password", "device_code": code}
    )
    assert oauth_error(bad_grant) == "unsupported_grant_type"
    no_client = await creator.post("/api/creator/device/code", data={"client_id": "curl"})
    assert oauth_error(no_client) == "invalid_client"

    # The approval page says the code expired.
    problem(
        await send(
            await people(DANIEL),
            "POST",
            "/api/creator/device/lookup",
            {"user_code": started["user_code"]},
        ),
        410,
        "code_expired",
    )


async def test_denied_in_the_browser(auth: AuthHarness, people: People, clock: Clock) -> None:
    await approved_team(auth, people)
    daniel = await people(DANIEL)
    creator = (await people(MAYA)).client
    started = await start(creator)
    decided = await ok(
        daniel, "POST", "/api/creator/device/deny", {"user_code": started["user_code"]}
    )
    assert decided["status"] == "denied"
    assert oauth_error(await poll(creator, started["device_code"])) == "access_denied"
    problem(
        await send(
            daniel,
            "POST",
            "/api/creator/device/approve",
            {"user_code": started["user_code"], "team_id": str(uuid.uuid4())},
        ),
        409,
        "code_used",
    )
    assert await token_rows(auth) == []


# --- who may approve -----------------------------------------------------------------------


async def test_only_builders_of_approved_teams_can_approve(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await team_with_builder(auth, people)  # pending
    daniel, leader = await people(DANIEL), await people(LEADER)
    creator = (await people(MAYA)).client
    started = await start(creator)
    code = started["user_code"]

    # Signed out: the approval API needs the web session.
    async with auth.from_ip("192.0.2.99") as stranger:
        problem(
            await send(stranger, "POST", "/api/creator/device/lookup", {"user_code": code}),
            401,
            "not_signed_in",
        )

    # Pending team: Daniel sees why, and can't approve.
    shown = await ok(daniel, "POST", "/api/creator/device/lookup", {"user_code": code})
    assert shown["teams"] == []
    assert [(b["team_name"], b["reason"]) for b in shown["blocked"]] == [
        ("Lamplight", "team_pending")
    ]
    problem(
        await send(
            daniel, "POST", "/api/creator/device/approve", {"user_code": code, "team_id": team_id}
        ),
        403,
        "not_a_builder",
    )

    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    # The leader isn't a builder; Maya isn't on the team at all.
    shown = await ok(leader, "POST", "/api/creator/device/lookup", {"user_code": code})
    assert [b["reason"] for b in shown["blocked"]] == ["not_builder"]
    maya = await people(MAYA)
    shown = await ok(maya, "POST", "/api/creator/device/lookup", {"user_code": code})
    assert (shown["teams"], shown["blocked"]) == ([], [])
    problem(
        await send(
            maya, "POST", "/api/creator/device/approve", {"user_code": code, "team_id": team_id}
        ),
        403,
        "not_a_builder",
    )
    # Daniel can now, but not for a team he isn't on.
    problem(
        await send(
            daniel,
            "POST",
            "/api/creator/device/approve",
            {"user_code": code, "team_id": str(uuid.uuid4())},
        ),
        403,
        "not_a_builder",
    )
    await ok(daniel, "POST", "/api/creator/device/approve", {"user_code": code, "team_id": team_id})

    # Rejected between approval and collection: Creator gets nothing.
    await ok(sam, "POST", f"/api/teams/{team_id}/reject", {"reason": "Not this time."})
    clock.advance(5)
    assert oauth_error(await poll(creator, started["device_code"])) == "access_denied"
    assert await token_rows(auth) == []


async def test_bad_codes_and_the_lookup_limit(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    await approved_team(auth, people)
    daniel = await people(DANIEL)
    problem(
        await send(daniel, "POST", "/api/creator/device/lookup", {"user_code": "nope"}),
        404,
        "code_not_found",
    )
    problem(
        await send(daniel, "POST", "/api/creator/device/lookup", {"user_code": "BCDF-GHJK"}),
        404,
        "code_not_found",
    )
    monkeypatch.setenv("PATHCREATORS_DEVICE_VERIFY_LIMIT_PER_USER", "3")
    get_settings.cache_clear()
    for _ in range(1):  # 2 used above, 1 left
        problem(
            await send(daniel, "POST", "/api/creator/device/lookup", {"user_code": "BCDF-GHJK"}),
            404,
            "code_not_found",
        )
    problem(
        await send(daniel, "POST", "/api/creator/device/lookup", {"user_code": "BCDF-GHJK"}),
        429,
        "too_many_attempts",
    )


async def test_starting_is_rate_limited_per_network(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_DEVICE_START_LIMIT_PER_IP", "2")
    get_settings.cache_clear()
    async with auth.from_ip("198.51.100.7") as terminal:
        await start(terminal.client)
        await start(terminal.client)
        third = await terminal.client.post(
            "/api/creator/device/code", data={"client_id": "creator"}
        )
        assert third.status_code == 429
        assert oauth_error(third) == "slow_down"
    async with auth.from_ip("198.51.100.8") as other:
        await start(other.client)  # another network is not affected


async def test_without_a_pepper_sign_in_is_unavailable(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", "too-short")
    get_settings.cache_clear()
    response = await auth.client.post("/api/creator/device/code", data={"client_id": "creator"})
    assert response.status_code == 503
    assert oauth_error(response) == "temporarily_unavailable"


# --- tokens per builder and revocation -----------------------------------------------------


async def test_one_more_computer_retires_the_oldest(
    auth: AuthHarness, people: People, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKENS_PER_BUILDER", "2")
    get_settings.cache_clear()
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    tokens = []
    for _ in range(3):
        async with auth.from_ip("192.0.2.20") as terminal:
            tokens.append(
                (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
            )
            clock.advance(1)
    async with auth.from_ip("192.0.2.20") as terminal:
        assert [(await me(terminal.client, t)).status_code for t in tokens] == [401, 200, 200]
    assert [r.revoked_reason for r in await token_rows(auth)] == ["replaced", None, None]


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        ("member_left", "member_left"),
        ("member_removed", "member_removed"),
        ("builder_off", "no_longer_builder"),
        ("rejected", "team_rejected"),
        ("withdrawn", "team_withdrawn"),
    ],
)
async def test_tokens_are_revoked_when_access_ends(
    auth: AuthHarness, people: People, clock: Clock, action: str, reason: str
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel, leader = await people(DANIEL), await people(LEADER)
    # Maya is on the team as a builder too: only team-wide events take her token.
    maya = await people(MAYA)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200
    ids = {
        m["display_name"]: m["user_id"]
        for m in (await ok(leader, "GET", f"/api/teams/{team_id}"))["members"]
    }
    await ok(maya, "PATCH", f"/api/teams/{team_id}/members/{ids['Maya']}", {"is_builder": True})

    async with auth.from_ip("192.0.2.30") as terminal:
        daniel_token = (await sign_in_creator(terminal.client, daniel, team_id, clock))[
            "access_token"
        ]
        maya_token = (await sign_in_creator(terminal.client, maya, team_id, clock))["access_token"]
    verifier = BuilderTokenVerifier((await _db(auth)).session, PEPPER.encode(), ttl_seconds=0)
    assert await verifier.verify(daniel_token) is not None

    members = f"/api/teams/{team_id}/members"
    if action == "member_left":
        await ok(daniel, "DELETE", f"{members}/{ids['Daniel']}")
    elif action == "member_removed":
        await ok(leader, "DELETE", f"{members}/{ids['Daniel']}")
    elif action == "builder_off":
        await ok(leader, "PATCH", f"{members}/{ids['Daniel']}", {"is_builder": False})
    elif action == "rejected":
        sam = await manager_of(auth, people, event_id)
        await ok(
            sam,
            "POST",
            f"/api/teams/{team_id}/reject",
            {"reason": "We have more teams than room this time."},
        )
    else:
        await ok(leader, "POST", f"/api/teams/{team_id}/withdraw")

    team_wide = action in ("rejected", "withdrawn")
    assert await verifier.verify(daniel_token) is None
    assert (await verifier.verify(maya_token) is None) is team_wide
    by_user = {str(r.user_id): r for r in await token_rows(auth)}
    assert by_user[ids["Daniel"]].revoked_reason == reason
    assert by_user[ids["Maya"]].revoked_reason == (reason if team_wide else None)

    # One audit entry for the revocation (later events find nothing left to revoke).
    async with (await _db(auth)).session() as db:
        count = (
            await db.execute(
                text(
                    "SELECT count(*) FROM audit_events"
                    " WHERE action = 'builder_token.revoked' AND team_id = :t"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalar_one()
    assert count == 1


async def test_verifier_caches_only_good_answers(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.40") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
    ticks = [0.0]
    verifier = BuilderTokenVerifier(
        (await _db(auth)).session, PEPPER.encode(), ttl_seconds=10, clock=lambda: ticks[0]
    )
    assert await verifier.verify(token) is not None
    assert await verifier.verify("pcb_" + "x" * 43) is None
    assert await verifier.verify("not a token") is None
    assert len(verifier._cache) == 1
    async with (await _db(auth)).session() as db:
        await db.execute(
            text("UPDATE builder_tokens SET revoked_at = now(), revoked_reason = 'admin'")
        )
        await db.commit()
    assert await verifier.verify(token) is not None  # cached for up to 10 s
    ticks[0] = 11
    assert await verifier.verify(token) is None
    assert PEPPER not in repr(verifier)


async def test_expired_tokens_stop_working(auth: AuthHarness, people: People, clock: Clock) -> None:
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.50") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
        async with (await _db(auth)).session() as db:
            await db.execute(
                text(
                    "UPDATE builder_tokens SET created_at = now() - interval '2 days',"
                    " expires_at = now() - interval '1 second'"
                )
            )
            await db.commit()
        assert (await me(terminal.client, token)).status_code == 401
    settings = get_settings(DeviceAuthSettings)
    verifier = builder_token_verifier((await _db(auth)).session, settings)
    assert await verifier.verify(token) is None


async def test_admin_cli_revokes_by_team_or_person(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathcreators.security.device.cli import _revoke

    _, team_id = await approved_team(auth, people)
    async with auth.from_ip("192.0.2.60") as terminal:
        token = (await sign_in_creator(terminal.client, await people(DANIEL), team_id, clock))[
            "access_token"
        ]
        monkeypatch.setenv("PATHCREATORS_DATABASE_URL", app_database_url)
        assert await _revoke(uuid.UUID(team_id), "nobody@example.org") == 1
        assert await _revoke(uuid.UUID(team_id), DANIEL) == 0
        assert (await me(terminal.client, token)).status_code == 401
    [row] = await token_rows(auth)
    assert row.revoked_reason == "admin"


# --- the window can change after sign-in ---------------------------------------------------


async def set_window(auth: AuthHarness, event_id: str, closes_in: timedelta) -> None:
    """Move the event's window close (and its end, to keep the event valid) to now + closes_in."""
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = now() - interval '10 days',"
                " window_opens_at = now() - interval '10 days',"
                " build_starts_at = now() - interval '10 days',"
                " window_closes_at = now() + :c, ends_at = now() + :c + interval '1 minute'"
                " WHERE id = :id"
            ),
            {"c": closes_in, "id": uuid.UUID(event_id)},
        )
        await db.commit()


async def test_tokens_follow_the_current_window_within_the_hard_cap(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.70") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
        verifier = BuilderTokenVerifier((await _db(auth)).session, PEPPER.encode(), ttl_seconds=0)

        # The window closed more than the grace period ago: the token stops, not revoked. The
        # gateway is told it expired with its event (it says "event closed", E06.S4).
        await set_window(auth, event_id, -timedelta(hours=2))
        assert (await me(terminal.client, token)).status_code == 401
        assert isinstance(await verifier.verify(token), ExpiredToken)

        # The event team extends the window again: the same token works, no new sign-in.
        await set_window(auth, event_id, timedelta(hours=3))
        who = await me(terminal.client, token)
        assert who.status_code == 200, who.text
        assert await verifier.verify(token) is not None
        ends = datetime.fromisoformat(who.json()["access_ends_at"])
        assert timedelta(hours=3, minutes=59) < ends - datetime.now(UTC) <= timedelta(hours=4)

        # But never past the hard cap set when the token was issued.
        await set_window(auth, event_id, timedelta(days=90))
        who = await me(terminal.client, token)
        assert who.status_code == 200
        assert who.json()["access_ends_at"] == who.json()["expires_at"]
        async with (await _db(auth)).session() as db:
            await db.execute(
                text(
                    "UPDATE builder_tokens SET created_at = now() - interval '2 days',"
                    " expires_at = now() - interval '1 second'"
                )
            )
            await db.commit()
        assert (await me(terminal.client, token)).status_code == 401
    [row] = await token_rows(auth)
    assert row.revoked_at is None


async def test_disabled_accounts_lose_their_tokens(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.80") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
        async with (await _db(auth)).session() as db:
            await db.execute(
                text("UPDATE users SET disabled_at = now() WHERE email = :e"), {"e": DANIEL}
            )
            await db.commit()
        assert (await me(terminal.client, token)).status_code == 401
    verifier = BuilderTokenVerifier((await _db(auth)).session, PEPPER.encode(), ttl_seconds=0)
    assert await verifier.verify(token) is None


async def test_the_page_only_shows_what_creator_would_say(
    auth: AuthHarness, people: People
) -> None:
    await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.90") as terminal:
        started = await start(
            terminal.client,
            client_name="Microsoft Windows Security - approve to continue",
            device_name="<b>IT\u202edesk</b>\x1b[31m",
        )
    shown = await ok(
        daniel, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]}
    )
    assert shown["client_name"] == "Creator (unrecognised version)"
    assert shown["device_name"] == "bITdeskb31m"


async def test_polling_is_limited_per_network(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_DEVICE_POLL_LIMIT_PER_IP", "2")
    get_settings.cache_clear()
    async with auth.from_ip("198.51.100.20") as terminal:
        assert oauth_error(await poll(terminal.client, "unknown")) == "invalid_grant"
        assert oauth_error(await poll(terminal.client, "unknown")) == "invalid_grant"
        third = await poll(terminal.client, "unknown")
        assert third.status_code == 429
        assert oauth_error(third) == "slow_down"


async def test_the_per_builder_limit_holds_when_sign_ins_finish_at_once(
    auth: AuthHarness, people: People, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKENS_PER_BUILDER", "1")
    get_settings.cache_clear()
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.100") as one, auth.from_ip("192.0.2.101") as two:
        codes = []
        for terminal in (one, two):
            started = await start(terminal.client)
            await ok(
                daniel,
                "POST",
                "/api/creator/device/approve",
                {"user_code": started["user_code"], "team_id": team_id},
            )
            codes.append((terminal, started["device_code"]))
        clock.advance(5)
        answers = await asyncio.gather(*(poll(t.client, c) for t, c in codes))
    assert [a.status_code for a in answers] == [200, 200]
    live = [r for r in await token_rows(auth) if r.revoked_at is None]
    assert len(live) == 1
