"""/api/teams through the HTTP API on a real database, as the least-privilege app role (E04.S3).

The story demo is ``test_demo_leader_invites_two_one_by_email_one_by_link``. The browser
version (Mailpit, Playwright) is ``frontend/e2e/teams-demo.spec.ts``.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import APIRouter, Depends
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.teams.service import TeamError, accept_invite, token_hash
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.integrations.email import EmailDeliveryError, EmailMessage
from pathcreators.security.auth.dependencies import require_event_role
from tests.db._auth_support import AuthHarness, auth_harness

LEADER = "lena.leader@example.org"
MAYA = "maya@example.org"
DANIEL = "daniel@example.org"
GRACE = "grace@example.org"

probe = APIRouter()
"""Routes guarded by ``require_event_role``, to prove team roles reach the guard."""


for _role in (Role.PARTICIPANT, Role.BUILDER, Role.LEADER):
    probe.add_api_route(
        f"/test/events/{{event_id}}/{_role.value}",
        lambda: {"ok": True},
        dependencies=[Depends(require_event_role(_role))],
    )


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    # The app connects as its least-privilege role, so the grants on the new tables are tested.
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    app.include_router(probe)
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness


class People:
    """One signed-in browser per person, each from its own IP (own cookies, own rate limits)."""

    def __init__(self, auth: AuthHarness, stack: AsyncExitStack) -> None:
        self.auth = auth
        self.stack = stack
        self.clients: dict[str, AuthHarness] = {}

    async def __call__(self, email: str) -> AuthHarness:
        if email not in self.clients:
            ip = f"10.0.{len(self.clients) // 250}.{len(self.clients) % 250 + 1}"
            client = await self.stack.enter_async_context(self.auth.from_ip(ip))
            await client.sign_in(email)
            self.clients[email] = client
        return self.clients[email]


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


async def _db(auth: AuthHarness) -> Database:
    database: Database = auth.app.state.database
    return database


async def make_event(
    auth: AuthHarness,
    *,
    max_teams: int = 10,
    max_team_size: int = 6,
    starts_in: timedelta = timedelta(days=2),
    name: str = "Build Night Beirut",
) -> str:
    """An event ``starts_in`` from now (by default inside the provisioning lead time, so an
    approved team is provisioned at once)."""
    starts = datetime.now(UTC).replace(microsecond=0) + starts_in
    event_id = uuid.uuid4()
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id, :name,"
                " 'Asia/Beirut', :s, :e, :b, :wo, :wc, :mt, :ms, 1000, 100, 10, 50)"
            ),
            {
                "id": event_id,
                "name": name,
                "s": starts,
                "e": starts + timedelta(hours=6),
                "b": starts + timedelta(minutes=30),
                "wo": starts,
                "wc": starts + timedelta(hours=5),
                "mt": max_teams,
                "ms": max_team_size,
            },
        )
        await db.commit()
    return str(event_id)


async def start_event_now(auth: AuthHarness, event_id: str) -> None:
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = now() - interval '1 hour',"
                " window_opens_at = now() - interval '1 hour',"
                " build_starts_at = now() - interval '30 minutes',"
                " window_closes_at = now() + interval '4 hours',"
                " ends_at = now() + interval '5 hours' WHERE id = :id"
            ),
            {"id": uuid.UUID(event_id)},
        )
        await db.commit()


async def send(client: AuthHarness, method: str, url: str, json: Any = None) -> Response:
    return await client.client.request(
        method, url, json=json, headers={"X-CSRF-Token": client.csrf}
    )


async def ok(client: AuthHarness, method: str, url: str, json: Any = None) -> Any:
    response = await send(client, method, url, json)
    assert response.status_code in (200, 201), response.text
    return response.json()


def problem(response: Response, status: int, code: str) -> str:
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["code"] == code
    message: str = detail["message"]
    return message


async def approve_directly(auth: AuthHarness, team_id: str) -> None:
    """Mark a team approved without the approval flow (no provisioning side effects)."""
    async with (await _db(auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'approved', decided_at = now() WHERE id = :t"),
            {"t": uuid.UUID(team_id)},
        )
        await db.commit()


async def register(client: AuthHarness, event_id: str, name: str = "Lamplight") -> dict[str, Any]:
    team: dict[str, Any] = await ok(
        client, "POST", "/api/teams", {"event_id": event_id, "name": name}
    )
    return team


def invite_token(mail: EmailMessage) -> str:
    match = re.search(r"/join#token=([A-Za-z0-9_\-]+)", mail.text)
    assert match, mail.text
    return match.group(1)


def mails_to(auth: AuthHarness, email: str) -> list[EmailMessage]:
    return [m for m in auth.outbox if m.to == email]


async def invite(auth: AuthHarness, leader: AuthHarness, team_id: str, email: str) -> str:
    await ok(leader, "POST", f"/api/teams/{team_id}/invites", {"email": email})
    return invite_token(mails_to(auth, email)[-1])


async def join_link(leader: AuthHarness, team_id: str) -> str:
    link = await ok(leader, "POST", f"/api/teams/{team_id}/join-link")
    match = re.search(r"/join#token=([A-Za-z0-9_\-]+)$", link["url"])
    assert match
    return match.group(1)


async def accept(client: AuthHarness, token: str) -> Response:
    return await send(client, "POST", "/api/teams/invites/accept", {"token": token})


async def audit_actions(auth: AuthHarness, team_id: str) -> list[str]:
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            text("SELECT action FROM audit_events WHERE team_id = :t ORDER BY seq"),
            {"t": uuid.UUID(team_id)},
        )
        return [r[0] for r in rows]


async def audit_details(auth: AuthHarness, team_id: str) -> str:
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            text("SELECT details::text, target_id FROM audit_events WHERE team_id = :t"),
            {"t": uuid.UUID(team_id)},
        )
        return " ".join(f"{r[0]} {r[1]}" for r in rows)


def roles(team: dict[str, Any]) -> dict[str, tuple[str, bool]]:
    return {m["display_name"]: (m["role"], m["is_builder"]) for m in team["members"]}


# --- the demo ----------------------------------------------------------------------------


async def test_demo_leader_invites_two_one_by_email_one_by_link(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team = await register(leader, event_id)
    assert team["status"] == "pending"
    assert team["my_role"] == "leader"
    assert roles(team) == {"Lena Leader": ("leader", False)}
    team_id = team["id"]

    # Maya by email: the email names the event, and nothing a person typed.
    email_token = await invite(auth, leader, team_id, MAYA)
    mail = mails_to(auth, MAYA)[-1]
    assert "Build Night Beirut" in mail.subject
    for private in ("Lamplight", "Lena", LEADER):
        assert private not in mail.text
        assert private not in (mail.html or "")
    assert "/join#token=" in mail.text
    # It says where the team and its leader are shown instead (#6).
    assert "which team it is and who leads it" in mail.text
    assert "which team it is and who leads it" in (mail.html or "")

    # Daniel by join link.
    link_token = await join_link(leader, team_id)

    maya = await people(MAYA)
    preview = await ok(maya, "POST", "/api/teams/invites/preview", {"token": email_token})
    assert preview["team_name"] == "Lamplight"
    assert preview["leader_name"] == "Lena Leader"
    assert preview["kind"] == "email"
    assert preview["sent_to"] == "m***@example.org"
    assert (await accept(maya, email_token)).json() == {"team_id": team_id, "joined": True}

    daniel = await people(DANIEL)
    assert (await accept(daniel, link_token)).status_code == 200

    # Daniel marks himself as a builder.
    me = (await ok(daniel, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    after = await ok(daniel, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": True})
    assert roles(after) == {
        "Lena Leader": ("leader", False),
        "Maya": ("member", False),
        "Daniel": ("member", True),
    }

    assert await audit_actions(auth, team_id) == [
        "team.registered",
        "team.invite_sent",
        "team.join_link_created",
        "team.member_joined",
        "team.member_joined",
        "team.member_updated",
    ]
    assert "@" not in await audit_details(auth, team_id)


# --- registering (REG-01, REG-04) ---------------------------------------------------------


async def test_register_makes_a_pending_team_with_you_as_leader(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    response = await send(
        leader,
        "POST",
        "/api/teams",
        {"event_id": event_id, "name": "  Lamp\tlight  team ", "is_builder": True},
    )
    assert response.status_code == 201, response.text
    team = response.json()
    assert team["name"] == "Lamp light team"
    assert team["status"] == "pending"
    assert team["event"]["id"] == event_id
    assert team["permissions"] == {
        "manage": True,
        "edit_own_flag": True,
        "leave": False,
        "changes_open": True,
    }
    assert roles(team) == {"Lena Leader": ("leader", True)}
    mine = await ok(leader, "GET", "/api/teams/mine")
    assert [(t["id"], t["my_role"]) for t in mine] == [(team["id"], "leader")]
    events = await ok(leader, "GET", "/api/teams/open-events")
    row = next(e for e in events if e["event"]["id"] == event_id)
    assert row["teams"] == 1
    assert row["my_team_id"] == team["id"]


async def test_one_team_per_person_per_event(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team = await register(leader, event_id)
    again = await send(leader, "POST", "/api/teams", {"event_id": event_id, "name": "Second"})
    message = problem(again, 409, "already_on_team")
    assert "Lamplight" in message

    # Joining another team for the same event is refused too, with a clear message (REG-04).
    other = await people(GRACE)
    other_team = await register(other, event_id, "Beacon")
    token = await join_link(other, other_team["id"])
    assert "only be on one team" in problem(await accept(leader, token), 409, "already_on_team")
    # A different event is fine.
    assert (await register(leader, await make_event(auth)))["id"] != team["id"]


async def test_register_respects_max_teams_and_the_event_start(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth, max_teams=1)
    first = await register(await people(LEADER), event_id)
    maya = await people(MAYA)
    # A pending registration doesn't fill the event (E14.S6 R-13): only approved teams count,
    # so a burst of throwaway registrations can't lock real teams out.
    rows = await ok(maya, "GET", "/api/teams/open-events")
    listed = next(e for e in rows if e["event"]["id"] == event_id)
    assert (listed["teams"], listed["full"]) == (1, False)
    second = await register(maya, event_id, "Also waiting")
    assert second["status"] == "pending"
    await approve_directly(auth, first["id"])
    grace = await people(GRACE)
    full = await send(grace, "POST", "/api/teams", {"event_id": event_id, "name": "Too late"})
    problem(full, 409, "event_full")
    rows = await ok(grace, "GET", "/api/teams/open-events")
    assert next(e for e in rows if e["event"]["id"] == event_id)["full"] is True

    started = await make_event(auth)
    await start_event_now(auth, started)
    closed = await send(maya, "POST", "/api/teams", {"event_id": started, "name": "Night owls"})
    problem(closed, 409, "registration_closed")
    assert started not in {
        e["event"]["id"] for e in await ok(maya, "GET", "/api/teams/open-events")
    }

    missing = await send(maya, "POST", "/api/teams", {"event_id": str(uuid.uuid4()), "name": "X"})
    problem(missing, 404, "not_found")
    blank = await send(maya, "POST", "/api/teams", {"event_id": started, "name": " \t "})
    problem(blank, 422, "invalid_team_name")


async def test_max_teams_holds_when_teams_register_at_once(
    auth: AuthHarness, people: People
) -> None:
    """With auto-approve on, teams registering at once never push the approved count past
    ``max_teams``: once it is reached the event is full (only approved teams fill it, R-13)."""
    event_id = await make_event(auth, max_teams=2)
    async with (await _db(auth)).session() as db:
        await db.execute(
            text("UPDATE events SET auto_approve_teams = true WHERE id = :id"),
            {"id": uuid.UUID(event_id)},
        )
        await db.commit()
    clients = [await people(f"leader{i}@example.org") for i in range(5)]
    results = await asyncio.gather(
        *(
            send(c, "POST", "/api/teams", {"event_id": event_id, "name": f"T{i}"})
            for i, c in enumerate(clients)
        )
    )
    assert sorted(r.status_code for r in results) == [201, 201, 409, 409, 409]
    assert [r.json()["status"] for r in results if r.status_code == 201] == ["approved"] * 2


async def test_signed_out_people_can_only_preview(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team = await register(leader, event_id)
    token = await join_link(leader, team["id"])
    await auth.refresh_csrf()  # the harness's own client is signed out
    preview = await auth.post("/api/teams/invites/preview", {"token": token})
    assert preview.status_code == 200
    assert preview.json()["kind"] == "link"
    assert preview.json()["sent_to"] is None
    problem(await accept(auth, token), 401, "not_signed_in")
    problem(await send(auth, "GET", f"/api/teams/{team['id']}"), 401, "not_signed_in")
    # Without the CSRF token even a preview is refused.
    no_csrf = await auth.client.post("/api/teams/invites/preview", json={"token": token})
    problem(no_csrf, 403, "csrf_failed")


# --- seeing a team ---------------------------------------------------------------------------


async def test_strangers_get_404_and_event_managers_can_look(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    team = await register(await people(LEADER), event_id)
    stranger = await people(GRACE)
    problem(await send(stranger, "GET", f"/api/teams/{team['id']}"), 404, "not_found")
    problem(await send(stranger, "GET", f"/api/teams/{team['id']}/invites"), 404, "not_found")
    problem(await send(stranger, "GET", f"/api/teams/{uuid.uuid4()}"), 404, "not_found")

    sam = await people("sam@example.org")
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, "sam@example.org")
        assert user is not None
        await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=uuid.UUID(event_id))
        await db.commit()
    seen = await ok(sam, "GET", f"/api/teams/{team['id']}")
    assert seen["my_role"] == "viewer"
    assert seen["permissions"]["manage"] is False
    # Looking is all they can do here.
    link = await send(sam, "POST", f"/api/teams/{team['id']}/join-link")
    problem(link, 403, "forbidden")


# --- invites (REG-02) -------------------------------------------------------------------------


async def test_email_invites_are_single_use_and_only_for_that_address(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    await ok(leader, "POST", f"/api/teams/{team_id}/invites", {"email": "  Maya@Example.org "})
    token = invite_token(mails_to(auth, MAYA)[-1])  # sent to the normalised address

    grace = await people(GRACE)
    wrong = problem(await accept(grace, token), 403, "invite_wrong_account")
    assert "m***@example.org" in wrong
    assert MAYA not in wrong

    maya = await people(MAYA)
    assert (await accept(maya, token)).json()["joined"] is True
    # Used: it can't be used again, even by the same person after leaving.
    me = (await ok(maya, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(maya, "DELETE", f"/api/teams/{team_id}/members/{me}")
    problem(await accept(maya, token), 410, "invite_invalid")


async def test_invites_are_stored_hashed_and_can_be_cancelled(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    first = await invite(auth, leader, team_id, MAYA)
    second = await invite(auth, leader, team_id, MAYA)  # a resend replaces the first
    async with (await _db(auth)).session() as db:
        stored = (
            await db.execute(text("SELECT token_hash, revoked_at IS NOT NULL FROM team_invites"))
        ).all()
        dump = (await db.execute(text("SELECT row_to_json(t)::text FROM team_invites t"))).all()
    assert {bytes(h) for h, _ in stored} == {token_hash(first), token_hash(second)}
    assert not any(first in row[0] or second in row[0] for row in dump)

    maya = await people(MAYA)
    problem(await accept(maya, first), 410, "invite_invalid")
    listed = await ok(leader, "GET", f"/api/teams/{team_id}/invites")
    assert [i["email"] for i in listed["invites"]] == [MAYA]
    after = await ok(leader, "DELETE", f"/api/teams/{team_id}/invites/{listed['invites'][0]['id']}")
    assert after["invites"] == []
    problem(await accept(maya, second), 410, "invite_invalid")
    assert (await audit_actions(auth, team_id))[-1] == "team.invite_revoked"


async def test_invites_expire(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    token = await invite(auth, leader, team_id, MAYA)
    link = await join_link(leader, team_id)
    async with (await _db(auth)).session() as db:
        await db.execute(text("UPDATE team_invites SET expires_at = now() - interval '1 minute'"))
        await db.commit()
    maya = await people(MAYA)
    problem(await accept(maya, token), 410, "invite_invalid")
    problem(await accept(maya, link), 410, "invite_invalid")
    preview = await send(maya, "POST", "/api/teams/invites/preview", {"token": link})
    problem(preview, 410, "invite_invalid")
    listed = await ok(leader, "GET", f"/api/teams/{team_id}/invites")
    assert listed["invites"] == []
    assert listed["join_link"]["expired"] is True


async def test_invite_expiry_never_outlives_registration(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth, starts_in=timedelta(hours=2))
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    link = await ok(leader, "POST", f"/api/teams/{team_id}/join-link")
    team = await ok(leader, "GET", f"/api/teams/{team_id}")
    assert datetime.fromisoformat(link["expires_at"]) == datetime.fromisoformat(
        team["event"]["starts_at"]
    )


async def test_join_link_can_be_regenerated_and_turned_off(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    old = await join_link(leader, team_id)
    new = await join_link(leader, team_id)
    maya = await people(MAYA)
    problem(await accept(maya, old), 410, "invite_invalid")
    assert (await accept(maya, new)).status_code == 200
    # A link works for more than one person.
    assert (await accept(await people(DANIEL), new)).status_code == 200
    # Using it again when you're already on the team changes nothing.
    assert (await accept(maya, new)).json() == {"team_id": team_id, "joined": False}

    listed = await ok(leader, "GET", f"/api/teams/{team_id}/invites")
    assert listed["join_link"]["url"] is None, "the link is only shown when it's made"
    off = await ok(leader, "DELETE", f"/api/teams/{team_id}/join-link")
    assert off["join_link"] is None
    problem(await accept(await people(GRACE), new), 410, "invite_invalid")
    problem(await send(leader, "DELETE", f"/api/teams/{team_id}/join-link"), 404, "not_found")
    actions = await audit_actions(auth, team_id)
    assert actions.count("team.join_link_created") == 2
    assert actions[-1] == "team.join_link_revoked"


async def test_only_the_leader_invites(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    maya = await people(MAYA)
    await accept(maya, await join_link(leader, team_id))
    for method, url, body in (
        ("POST", f"/api/teams/{team_id}/invites", {"email": GRACE}),
        ("GET", f"/api/teams/{team_id}/invites", None),
        ("POST", f"/api/teams/{team_id}/join-link", None),
        ("POST", f"/api/teams/{team_id}/withdraw", None),
    ):
        problem(await send(maya, method, url, body), 403, "forbidden")
    assert not mails_to(auth, GRACE)


async def test_invite_checks(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth, max_team_size=2)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    url = f"/api/teams/{team_id}/invites"
    problem(await send(leader, "POST", url, {"email": "not an address"}), 422, "invalid_email")
    problem(await send(leader, "POST", url, {"email": LEADER}), 409, "already_member")
    await accept(await people(MAYA), await join_link(leader, team_id))
    problem(await send(leader, "POST", url, {"email": GRACE}), 409, "team_full")


async def test_a_failed_invite_email_leaves_no_working_invite(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]

    async def broken(message: EmailMessage) -> None:
        raise EmailDeliveryError("SMTP delivery failed: ConnectionRefusedError")

    monkeypatch.setattr(auth.runtime.email.transport, "send", broken)
    response = await send(leader, "POST", f"/api/teams/{team_id}/invites", {"email": MAYA})
    assert "join link" in problem(response, 503, "email_not_sent")
    # Sent after the commit, so the invite exists, but it was cancelled straight away.
    async with (await _db(auth)).session() as db:
        open_invites = await db.execute(
            text("SELECT count(*) FROM team_invites WHERE revoked_at IS NULL")
        )
        assert open_invites.scalar() == 0
        reason = await db.execute(
            text(
                "SELECT details->>'reason' FROM audit_events"
                " WHERE action = 'team.invite_revoked' AND team_id = :t"
            ),
            {"t": uuid.UUID(team_id)},
        )
        assert reason.scalar_one() == "email_not_sent"
    assert (await audit_actions(auth, team_id))[-2:] == ["team.invite_sent", "team.invite_revoked"]
    listed = await ok(leader, "GET", f"/api/teams/{team_id}/invites")
    assert listed["invites"] == []


async def test_too_many_invites_are_refused(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth, max_team_size=20)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    from pathcreators.domain.teams import service

    for i in range(service.MAX_OPEN_EMAIL_INVITES):
        await ok(leader, "POST", f"/api/teams/{team_id}/invites", {"email": f"p{i}@example.org"})
    extra = await send(leader, "POST", f"/api/teams/{team_id}/invites", {"email": GRACE})
    problem(extra, 429, "too_many_invites")


# --- max team size under concurrency -------------------------------------------------------


async def test_registering_needs_a_confirmed_email(auth: AuthHarness, people: People) -> None:
    """An account an admin created ahead of its first sign-in has an unconfirmed address; it
    can't register a team until the person proves they own it (E14.S6 R-13)."""
    event_id = await make_event(auth)
    maya = await people(MAYA)
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE user_identities SET email_verified = false"
                " WHERE user_id = (SELECT user_id FROM user_identities WHERE email = :e)"
            ),
            {"e": MAYA},
        )
        await db.commit()
    refused = await send(maya, "POST", "/api/teams", {"event_id": event_id, "name": "Unproven"})
    assert "Confirm your email" in problem(refused, 403, "email_unconfirmed")
    # Signing in again proves the address.
    await maya.sign_in(MAYA)
    assert (await register(maya, event_id, "Proven"))["status"] == "pending"


async def test_a_full_team_refuses_more_members(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth, max_team_size=2)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    link = await join_link(leader, team_id)
    assert (await accept(await people(MAYA), link)).status_code == 200
    message = problem(await accept(await people(DANIEL), link), 409, "team_full")
    assert "up to 2 people" in message
    preview = await ok(await people(GRACE), "POST", "/api/teams/invites/preview", {"token": link})
    assert preview["full"] is True


async def test_max_team_size_holds_when_people_join_at_once(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth, max_team_size=3)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    link = await join_link(leader, team_id)
    joiners = [await people(f"joiner{i}@example.org") for i in range(6)]
    results = await asyncio.gather(*(accept(j, link) for j in joiners))
    assert sorted(r.status_code for r in results) == [200, 200, 409, 409, 409, 409]
    team = await ok(leader, "GET", f"/api/teams/{team_id}")
    assert len(team["members"]) == 3


async def test_accepting_waits_for_the_team_row_lock(auth: AuthHarness, people: People) -> None:
    """The second accept blocks on the team's row lock until the first commits, then sees the
    team is full. Without the lock both would count 1 member and both would join."""
    event_id = await make_event(auth, max_team_size=2)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    link = await join_link(leader, team_id)
    maya_id, daniel_id = uuid.uuid4(), uuid.uuid4()
    database = await _db(auth)
    async with database.session() as db:
        for uid, email in ((maya_id, MAYA), (daniel_id, DANIEL)):
            await db.execute(
                text("INSERT INTO users (id, email, display_name) VALUES (:id, :e, :e)"),
                {"id": uid, "e": email},
            )
        await db.commit()

    now = datetime.now(UTC)
    async with database.session() as first, database.session() as second:
        await accept_invite(first, link, user_id=maya_id, user_email=MAYA, now=now)
        waiting = asyncio.create_task(
            accept_invite(second, link, user_id=daniel_id, user_email=DANIEL, now=now)
        )
        await asyncio.sleep(0.3)
        assert not waiting.done(), "the second accept must wait for the first one's lock"
        await first.commit()
        with pytest.raises(TeamError) as error:
            await waiting
        assert error.value.code == "team_full"
        await second.rollback()


# --- builder flag, leadership, leaving (REG-03, REG-05) ------------------------------------


async def _team_of_three(auth: AuthHarness, people: People) -> tuple[str, str, dict[str, str]]:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    link = await join_link(leader, team_id)
    for email in (MAYA, DANIEL):
        assert (await accept(await people(email), link)).status_code == 200
    team = await ok(leader, "GET", f"/api/teams/{team_id}")
    ids = {m["display_name"]: m["user_id"] for m in team["members"]}
    return event_id, team_id, ids


async def test_builder_flag_rules(auth: AuthHarness, people: People) -> None:
    event_id, team_id, ids = await _team_of_three(auth, people)
    maya, leader = await people(MAYA), await people(LEADER)
    url = f"/api/teams/{team_id}/members"
    # Your own flag: yes. Someone else's: only as leader.
    await ok(maya, "PATCH", f"{url}/{ids['Maya']}", {"is_builder": True})
    problem(
        await send(maya, "PATCH", f"{url}/{ids['Daniel']}", {"is_builder": True}), 403, "forbidden"
    )
    team = await ok(leader, "PATCH", f"{url}/{ids['Daniel']}", {"is_builder": True})
    team = await ok(leader, "PATCH", f"{url}/{ids['Maya']}", {"is_builder": False})
    assert roles(team) == {
        "Lena Leader": ("leader", False),
        "Maya": ("member", False),
        "Daniel": ("member", True),
    }
    # Setting what's already set writes nothing.
    await ok(leader, "PATCH", f"{url}/{ids['Daniel']}", {"is_builder": True})
    assert (await audit_actions(auth, team_id)).count("team.member_updated") == 3

    # Until the event starts (REG-03).
    await start_event_now(auth, event_id)
    late = await send(maya, "PATCH", f"{url}/{ids['Maya']}", {"is_builder": True})
    problem(late, 409, "registration_closed")
    seen = await ok(maya, "GET", f"/api/teams/{team_id}")
    assert seen["permissions"]["edit_own_flag"] is False


async def test_team_roles_reach_require_event_role(auth: AuthHarness, people: People) -> None:
    event_id, team_id, ids = await _team_of_three(auth, people)
    leader, maya, grace = await people(LEADER), await people(MAYA), await people(GRACE)
    await ok(leader, "PATCH", f"/api/teams/{team_id}/members/{ids['Daniel']}", {"is_builder": True})
    daniel = await people(DANIEL)

    async def allowed(client: AuthHarness, role: Role) -> bool:
        response = await client.client.get(f"/test/events/{event_id}/{role.value}")
        assert response.status_code in (200, 403), response.text
        return response.status_code == 200

    # Pending team: participant (and leader) from the start, but no builder yet.
    assert [await allowed(leader, r) for r in (Role.PARTICIPANT, Role.LEADER)] == [True, True]
    assert await allowed(leader, Role.BUILDER) is False
    assert await allowed(daniel, Role.PARTICIPANT) is True
    assert await allowed(daniel, Role.BUILDER) is False, "builder needs an approved team"
    assert await allowed(daniel, Role.LEADER) is False
    assert await allowed(maya, Role.PARTICIPANT) is True
    assert await allowed(maya, Role.BUILDER) is False
    assert await allowed(grace, Role.PARTICIPANT) is False

    # Approved (E05.S4 will do this): the builder flag now counts.
    async with (await _db(auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'approved' WHERE id = :t"), {"t": uuid.UUID(team_id)}
        )
        await db.commit()
    assert await allowed(daniel, Role.BUILDER) is True
    assert await allowed(maya, Role.BUILDER) is False
    assert await allowed(leader, Role.LEADER) is True
    other_event = await make_event(auth)
    response = await leader.client.get(f"/test/events/{other_event}/participant")
    assert response.status_code == 403


async def test_leadership_transfer(auth: AuthHarness, people: People) -> None:
    _, team_id, ids = await _team_of_three(auth, people)
    leader, maya = await people(LEADER), await people(MAYA)
    url = f"/api/teams/{team_id}/leader"
    problem(await send(maya, "POST", url, {"user_id": ids["Daniel"]}), 403, "forbidden")
    problem(await send(leader, "POST", url, {"user_id": str(uuid.uuid4())}), 404, "not_found")
    team = await ok(leader, "POST", url, {"user_id": ids["Maya"]})
    assert team["leader_user_id"] == ids["Maya"]
    assert team["my_role"] == "member"
    assert roles(team)["Maya"][0] == "leader"
    assert roles(team)["Lena Leader"][0] == "member"
    # The old leader can't act as leader any more; the new one can.
    problem(await send(leader, "POST", f"/api/teams/{team_id}/join-link"), 403, "forbidden")
    await ok(maya, "POST", f"/api/teams/{team_id}/join-link")
    async with (await _db(auth)).session() as db:
        details = (
            await db.execute(
                text(
                    "SELECT details FROM audit_events WHERE action = 'team.leader_transferred'"
                    " AND team_id = :t"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalar_one()
    assert details == {"from_user_id": ids["Lena Leader"], "to_user_id": ids["Maya"]}


async def test_leave_and_remove(auth: AuthHarness, people: People) -> None:
    _, team_id, ids = await _team_of_three(auth, people)
    leader, maya, daniel = await people(LEADER), await people(MAYA), await people(DANIEL)
    url = f"/api/teams/{team_id}/members"
    problem(await send(maya, "DELETE", f"{url}/{ids['Daniel']}"), 403, "forbidden")
    message = problem(
        await send(leader, "DELETE", f"{url}/{ids['Lena Leader']}"), 409, "leader_cannot_leave"
    )
    assert "Make someone else the leader" in message
    await ok(maya, "DELETE", f"{url}/{ids['Maya']}")  # Maya leaves
    problem(await send(maya, "GET", f"/api/teams/{team_id}"), 404, "not_found")
    left = await ok(maya, "GET", "/api/teams/mine")
    assert left == []
    removed = await ok(leader, "DELETE", f"{url}/{ids['Daniel']}")  # Daniel is removed
    problem(await send(daniel, "GET", f"/api/teams/{team_id}"), 404, "not_found")
    team = await ok(leader, "GET", f"/api/teams/{team_id}")
    assert list(roles(team)) == ["Lena Leader"]
    actions = await audit_actions(auth, team_id)
    assert actions[-3:] == ["team.member_left", "team.member_removed", "team.join_link_created"]
    assert removed["join_link"]["url"].startswith("http://127.0.0.1:5173/join#token=")


async def test_removing_someone_replaces_the_join_link(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    old = await join_link(leader, team_id)
    daniel = await people(DANIEL)
    await accept(daniel, old)
    me = (await ok(daniel, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    removed = await ok(leader, "DELETE", f"/api/teams/{team_id}/members/{me}")
    # Daniel can't use the old link to come straight back; the new one works for others.
    problem(await accept(daniel, old), 410, "invite_invalid")
    new = removed["join_link"]["url"].rsplit("#token=", 1)[1]
    assert (await accept(await people(MAYA), new)).status_code == 200
    # Leaving on your own doesn't touch the link; nor does removing when there is none.
    maya_id = (await ok(await people(MAYA), "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(await people(MAYA), "DELETE", f"/api/teams/{team_id}/members/{maya_id}")
    assert (await accept(await people(GRACE), new)).status_code == 200
    await ok(leader, "DELETE", f"/api/teams/{team_id}/join-link")
    grace_id = (await ok(await people(GRACE), "GET", f"/api/teams/{team_id}"))["my_user_id"]
    gone = await ok(leader, "DELETE", f"/api/teams/{team_id}/members/{grace_id}")
    assert gone["join_link"] is None


async def test_joining_another_way_closes_open_email_invites(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    emailed = await invite(auth, leader, team_id, MAYA)
    maya = await people(MAYA)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200
    listed = await ok(leader, "GET", f"/api/teams/{team_id}/invites")
    assert listed["invites"] == []
    # It can't be used later either (say after leaving), and the audit entry says why.
    me = (await ok(maya, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(maya, "DELETE", f"/api/teams/{team_id}/members/{me}")
    problem(await accept(maya, emailed), 410, "invite_invalid")
    async with (await _db(auth)).session() as db:
        joined = (
            await db.execute(
                text(
                    "SELECT details FROM audit_events WHERE action = 'team.member_joined'"
                    " AND team_id = :t"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalar_one()
    assert len(joined["revoked_invite_ids"]) == 1


async def test_strangers_get_404_on_every_write(auth: AuthHarness, people: People) -> None:
    _, team_id, ids = await _team_of_three(auth, people)
    stranger = await people(GRACE)
    writes = [
        ("POST", f"/api/teams/{team_id}/invites", {"email": "x@example.org"}),
        ("DELETE", f"/api/teams/{team_id}/invites/{uuid.uuid4()}", None),
        ("POST", f"/api/teams/{team_id}/join-link", None),
        ("DELETE", f"/api/teams/{team_id}/join-link", None),
        ("PATCH", f"/api/teams/{team_id}/members/{ids['Maya']}", {"is_builder": True}),
        ("DELETE", f"/api/teams/{team_id}/members/{ids['Maya']}", None),
        ("POST", f"/api/teams/{team_id}/leader", {"user_id": ids["Maya"]}),
        ("POST", f"/api/teams/{team_id}/withdraw", None),
    ]
    for method, url, body in writes:
        problem(await send(stranger, method, url, body), 404, "not_found")
    # The same once the team is withdrawn, for strangers and former members alike.
    await ok(await people(LEADER), "POST", f"/api/teams/{team_id}/withdraw")
    for client in (stranger, await people(MAYA)):
        for method, url, body in writes:
            problem(await send(client, method, url, body), 404, "not_found")


# --- withdrawal (REG-06) -----------------------------------------------------------------


async def test_withdrawal_frees_everyone_and_tells_them(auth: AuthHarness, people: People) -> None:
    event_id, team_id, _ = await _team_of_three(auth, people)
    leader = await people(LEADER)
    pending = await invite(auth, leader, team_id, GRACE)
    link = await join_link(leader, team_id)
    sent_before = len(auth.outbox)

    team = await ok(leader, "POST", f"/api/teams/{team_id}/withdraw")
    assert team["status"] == "withdrawn"
    assert team["withdrawn_at"] is not None
    assert team["members"] == []
    assert team["permissions"]["manage"] is False

    notified = auth.outbox[sent_before:]
    assert sorted(m.to for m in notified) == [DANIEL, MAYA]
    assert all("was withdrawn" in m.subject and "Lamplight" in m.text for m in notified)

    grace = await people(GRACE)
    problem(await accept(grace, pending), 410, "invite_invalid")
    problem(await accept(grace, link), 410, "invite_invalid")
    problem(await send(leader, "POST", f"/api/teams/{team_id}/withdraw"), 409, "team_withdrawn")
    problem(await send(await people(MAYA), "GET", f"/api/teams/{team_id}"), 404, "not_found")

    # Everyone is free to join or register another team, and the team doesn't count any more.
    assert (await register(await people(MAYA), event_id, "Beacon"))["status"] == "pending"
    rows = await ok(leader, "GET", "/api/teams/open-events")
    assert next(e for e in rows if e["event"]["id"] == event_id)["teams"] == 1

    async with (await _db(auth)).session() as db:
        details = (
            await db.execute(
                text(
                    "SELECT details FROM audit_events WHERE action = 'team.withdrawn'"
                    " AND team_id = :t"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalar_one()
    assert details["previous_status"] == "pending"
    assert details["members_notified"] == 2
    assert len(details["member_user_ids"]) == 3
    assert len(details["revoked_invite_ids"]) == 2


async def test_withdrawal_only_before_the_event(auth: AuthHarness, people: People) -> None:
    event_id, team_id, ids = await _team_of_three(auth, people)
    leader = await people(LEADER)
    await start_event_now(auth, event_id)
    problem(
        await send(leader, "POST", f"/api/teams/{team_id}/withdraw"), 409, "registration_closed"
    )
    problem(
        await send(leader, "DELETE", f"/api/teams/{team_id}/members/{ids['Maya']}"),
        409,
        "registration_closed",
    )
    problem(
        await send(leader, "POST", f"/api/teams/{team_id}/join-link"), 409, "registration_closed"
    )
    # Handing over still works on the night.
    await ok(leader, "POST", f"/api/teams/{team_id}/leader", {"user_id": ids["Maya"]})
