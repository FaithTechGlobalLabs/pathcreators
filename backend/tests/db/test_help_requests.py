"""Help requests end to end on a real database, as the least-privilege app role (E11.S2,
TBX-04, INS-10).

The story demo is ``test_demo_doctor_send_reaches_the_inbox_and_the_member_sees_it_resolved``:
Creator signs in (device flow), sends exactly the body ``creator doctor --send`` sends
(``cli/cmd/testdata/help_request.golden.json``, kept in step by the Go test
``TestHelpRequestGolden``) with a builder token; the request appears in the event manager's
console inbox with the team context and the doctor report; the manager assigns it to another
manager and resolves it with a note; the member sees the status and the note on the team page
API, and the right people get emails.
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators import outbox
from pathcreators.api import help as help_router
from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import revoke_role
from pathcreators.help.retention import delete_expired_help_requests, export_help_requests
from pathcreators.privacy.erasure import delete_account
from pathcreators.privacy.registry import load_personal_data, policies, sources
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_device_flow import Clock, approved_team, sign_in_creator
from tests.db.test_team_approval import SAM, manager_of
from tests.db.test_teams_api import (
    DANIEL,
    LEADER,
    MAYA,
    People,
    _db,
    accept,
    join_link,
    make_event,
    ok,
    people,
    problem,
    register,
    send,
)

__all__ = ["people"]

GOLDEN = Path(__file__).resolve().parents[3] / "cli/cmd/testdata/help_request.golden.json"
PEPPER = secrets.token_urlsafe(32)  # generated per run, never a fixed value
RUTH = "ruth.manager@example.org"
# Shaped like a builder token, made at run time: the server must never keep it.
FAKE_TOKEN = "pcb_" + secrets.token_urlsafe(32)


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", PEPPER)
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    # The harness truncates users with CASCADE, which empties help_requests too.
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness
    await outbox.stop_scheduled_retry()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    from pathcreators.security.device import router as device_router

    c = Clock()
    monkeypatch.setattr(device_router, "utcnow", c)
    return c


def golden() -> dict[str, Any]:
    body: dict[str, Any] = json.loads(GOLDEN.read_text())
    return body


async def creator_post(auth: AuthHarness, token: str, body: Any) -> Any:
    async with auth.from_ip("192.0.2.20") as terminal:
        return await terminal.client.post(
            "/api/help/creator",
            content=json.dumps(body),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )


def mails(auth: AuthHarness, to: str) -> list[Any]:
    return [m for m in auth.outbox if m.to == to]


async def audit_rows(auth: AuthHarness, team_id: str) -> list[tuple[str, str]]:
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            text(
                "SELECT action, details::text FROM audit_events WHERE team_id = :t"
                " AND action LIKE 'help_request.%' ORDER BY seq"
            ),
            {"t": uuid.UUID(team_id)},
        )
        return [(r[0], r[1]) for r in rows]


# --- the demo ------------------------------------------------------------------------------


async def test_demo_doctor_send_reaches_the_inbox_and_the_member_sees_it_resolved(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    sam = await manager_of(auth, people, event_id)
    ruth = await manager_of(auth, people, event_id, RUTH)

    # creator login, then creator doctor --send (the exact body the Go code sends), with a
    # token pasted into the message that must not be kept.
    token = (await sign_in_creator(auth.client, daniel, team_id, clock))["access_token"]
    body = golden()
    body["message"] += f" I tried with {FAKE_TOKEN}"
    # The token that sends the request is removed as itself, whatever its shape.
    body["doctor_report"]["checks"][0]["fix"] = f"token was {token}"
    auth.outbox.clear()
    response = await creator_post(auth, token, body)
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    created = response.json()
    assert created["status"] == "open"
    assert created["source"] == "creator"
    assert created["has_doctor_report"] is True
    assert created["redactions"] == 2
    assert created["team_page_url"] == f"http://127.0.0.1:5173/teams/{team_id}"
    assert FAKE_TOKEN not in response.text

    # TBX-04: the event's managers are told, without the member's words.
    for manager in (SAM, RUTH):
        [mail] = mails(auth, manager)
        assert mail.subject == "A team at Build Night Beirut asked for help"
        assert "Lamplight" in mail.text
        assert "http://127.0.0.1:5173/console" in mail.text
        assert "gateway" not in mail.text

    # It appears in the console inbox.
    inbox = await ok(sam, "GET", f"/api/help/events/{event_id}")
    assert inbox["counts"] == {"open": 1, "in_progress": 0, "resolved": 0}
    assert {m["display_name"] for m in inbox["managers"]} >= {"Sam Manager", "Ruth Manager"}
    [item] = inbox["requests"]
    assert item["id"] == created["id"]
    assert (item["team_name"], item["raised_by"]["display_name"]) == ("Lamplight", "Daniel")
    assert item["doctor"] == {
        "overall": "fail",
        "failed": 1,
        "warnings": 1,
        "creator_version": "0.0.0-dev",
    }
    assert item["message"].endswith("I tried with [removed]")

    detail = await ok(sam, "GET", f"/api/help/requests/{item['id']}")
    report = detail["doctor_report"]
    expected = golden()["doctor_report"]
    expected["checks"][0]["fix"] = "token was [removed]"
    assert report == expected
    context = detail["team_context"]
    assert context["team"] == {
        "id": team_id,
        "name": "Lamplight",
        "status": "approved",
        "members": 2,
        "builders": 1,
    }
    assert (context["event"]["id"], context["event"]["status"]) == (event_id, "upcoming")
    # Approval queued the hosting space; nothing has run yet in this test.
    assert context["environment"]["state"] == "approved"
    parts = {p["part"]: p["state"] for p in context["environment"]["parts"]}
    # Other stories add parts (E07.S4's web_address); these two are always there.
    assert parts.items() >= {"database": "pending", "namespace": "pending"}.items()
    assert context["repository"]["stage"] == "waiting_for_environment"
    assert context["app"] == {"deployed": False, "url": None}

    # Sam gives it to Ruth: it moves to in progress; Ruth and Daniel hear about it.
    auth.outbox.clear()
    me_ruth = (await ok(ruth, "GET", "/api/auth/session"))["user"]["id"]
    assigned = await ok(
        sam, "PATCH", f"/api/help/requests/{item['id']}", {"handled_by_user_id": me_ruth}
    )
    assert assigned["status"] == "in_progress"
    assert assigned["handled_by"]["display_name"] == "Ruth Manager"
    [to_ruth] = mails(auth, RUTH)
    assert to_ruth.subject == "A help request from Lamplight is yours"
    assert "Sam Manager gave you" in to_ruth.text
    [to_daniel] = mails(auth, DANIEL)
    assert to_daniel.subject == "Someone is looking at your help request"
    assert "Ruth Manager is looking" in to_daniel.text

    # Ruth resolves it with a note; Daniel gets the note by email.
    auth.outbox.clear()
    resolved = await ok(
        ruth,
        "PATCH",
        f"/api/help/requests/{item['id']}",
        {"status": "resolved", "note": "The gateway was down for 5 minutes. Try again now."},
    )
    assert resolved["status"] == "resolved"
    assert resolved["resolved_at"] is not None
    [done] = mails(auth, DANIEL)
    assert done.subject == "Your help request is resolved"
    assert "The gateway was down" in done.text
    assert mails(auth, SAM) == []

    # The member sees the status and the note on the team page.
    mine = await ok(daniel, "GET", f"/api/help/teams/{team_id}/mine")
    [seen] = mine["requests"]
    assert (seen["status"], seen["note"]) == (
        "resolved",
        "The gateway was down for 5 minutes. Try again now.",
    )
    assert seen["handled_by"]["display_name"] == "Ruth Manager"
    assert mine["can_ask"] is True

    # Filter by status.
    assert (await ok(sam, "GET", f"/api/help/events/{event_id}?status=open"))["requests"] == []
    only = await ok(sam, "GET", f"/api/help/events/{event_id}?status=resolved")
    assert [r["id"] for r in only["requests"]] == [item["id"]]

    # Everything is audited, with counts and ids, never the words or the token.
    rows = await audit_rows(auth, team_id)
    assert [a for a, _ in rows] == [
        "help_request.created",
        "help_request.assigned",
        "help_request.status_changed",
        "help_request.status_changed",
        "help_request.note_updated",
    ]
    created_details = json.loads(rows[0][1])
    assert created_details["source"] == "creator"
    assert created_details["has_doctor_report"] is True
    assert created_details["redactions"] == 2
    everything = " ".join(d for _, d in rows)
    assert FAKE_TOKEN not in everything
    assert "gateway" not in everything

    # The token is nowhere in the database.
    async with (await _db(auth)).session() as db:
        stored = (
            await db.execute(text("SELECT message, doctor_report::text FROM help_requests"))
        ).one()
        assert FAKE_TOKEN not in str(stored)
        assert token not in str(stored)


# --- the team page -------------------------------------------------------------------------


async def test_get_help_from_the_team_page_only_for_members(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    sam = await manager_of(auth, people, event_id)
    maya = await people(MAYA)

    made = await ok(leader, "POST", f"/api/help/teams/{team_id}", {"message": "  Stuck  "})
    assert (made["source"], made["message"], made["has_doctor_report"]) == ("web", "Stuck", False)
    # An empty message is fine: the team context is the request.
    assert (await ok(leader, "POST", f"/api/help/teams/{team_id}", {}))["message"] is None

    # Not on the team (another person, the event's manager, a team that doesn't exist): 404.
    for client, team in ((maya, team_id), (sam, team_id), (leader, str(uuid.uuid4()))):
        response = await send(client, "POST", f"/api/help/teams/{team}", {})
        problem(response, 404, "not_found")
        problem(await send(client, "GET", f"/api/help/teams/{team}/mine"), 404, "not_found")

    # Maya joins: she sees only her own requests, not the leader's.
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200
    assert (await ok(maya, "GET", f"/api/help/teams/{team_id}/mine"))["requests"] == []
    assert len((await ok(leader, "GET", f"/api/help/teams/{team_id}/mine"))["requests"]) == 2

    # Signed out: 401. Too long: 422. Withdrawn: 409.
    async with auth.from_ip("10.9.9.9") as stranger:
        assert (await send(stranger, "POST", f"/api/help/teams/{team_id}", {})).status_code == 401
    too_long = await send(leader, "POST", f"/api/help/teams/{team_id}", {"message": "x" * 2001})
    assert too_long.status_code == 422
    await ok(leader, "POST", f"/api/teams/{team_id}/withdraw")
    problem(await send(leader, "POST", f"/api/help/teams/{team_id}", {}), 404, "not_found")


async def test_requests_are_rate_limited_per_member(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_HELP_REQUESTS_PER_WINDOW", "2")
    get_settings.cache_clear()
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    maya = await people(MAYA)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200

    for _ in range(2):
        await ok(leader, "POST", f"/api/help/teams/{team_id}", {"message": "help"})
    refused = await send(leader, "POST", f"/api/help/teams/{team_id}", {"message": "help"})
    message = problem(refused, 429, "too_many_requests")
    assert "find an organiser in the room" in message
    assert 3500 <= int(refused.headers["retry-after"]) <= 3601
    mine = await ok(leader, "GET", f"/api/help/teams/{team_id}/mine")
    assert mine["can_ask"] is False
    assert mine["retry_after_seconds"] > 3500

    # Per member: Maya on the same team still can.
    await ok(maya, "POST", f"/api/help/teams/{team_id}", {})

    # An hour later the leader can again.
    monkeypatch.setattr(help_router, "utcnow", lambda: datetime.now(UTC) + timedelta(seconds=3601))
    await ok(leader, "POST", f"/api/help/teams/{team_id}", {})


# --- the inbox -----------------------------------------------------------------------------


async def test_only_the_events_managers_use_the_inbox(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    other_event = await make_event(auth, name="Build Night Amman")
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    request_id = (await ok(leader, "POST", f"/api/help/teams/{team_id}", {}))["id"]
    await manager_of(auth, people, event_id)
    elsewhere = await manager_of(auth, people, other_event, RUTH)

    # A participant (even the requester) and another event's manager get no inbox.
    for client in (leader, elsewhere):
        problem(await send(client, "GET", f"/api/help/events/{event_id}"), 403, "forbidden")
        url = f"/api/help/requests/{request_id}"
        problem(await send(client, "GET", url), 404, "not_found")
        problem(await send(client, "PATCH", url, {"status": "resolved"}), 404, "not_found")
    # The other event's inbox doesn't show it.
    assert (await ok(elsewhere, "GET", f"/api/help/events/{other_event}"))["requests"] == []


async def test_assign_only_to_a_manager_and_reopen(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    other_event = await make_event(auth, name="Build Night Amman")
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    request_id = (await ok(leader, "POST", f"/api/help/teams/{team_id}", {}))["id"]
    sam = await manager_of(auth, people, event_id)
    ruth = await manager_of(auth, people, other_event, RUTH)
    url = f"/api/help/requests/{request_id}"

    leader_id = (await ok(leader, "GET", "/api/auth/session"))["user"]["id"]
    ruth_id = (await ok(ruth, "GET", "/api/auth/session"))["user"]["id"]
    sam_id = (await ok(sam, "GET", "/api/auth/session"))["user"]["id"]
    for who in (leader_id, ruth_id, str(uuid.uuid4())):
        response = await send(sam, "PATCH", url, {"handled_by_user_id": who})
        problem(response, 422, "not_a_manager")

    # Taking it yourself: no email to yourself, one to the member.
    auth.outbox.clear()
    taken = await ok(sam, "PATCH", url, {"handled_by_user_id": sam_id})
    assert taken["status"] == "in_progress"
    assert mails(auth, SAM) == []
    assert len(mails(auth, LEADER)) == 1

    # A note alone tells nobody; resolving then reopening clears resolved_at.
    auth.outbox.clear()
    noted = await ok(sam, "PATCH", url, {"note": "Looking into the repo"})
    assert noted["note"] == "Looking into the repo"
    assert auth.outbox == []
    assert (await ok(sam, "PATCH", url, {"status": "resolved"}))["resolved_at"] is not None
    reopened = await ok(sam, "PATCH", url, {"status": "open"})
    assert (reopened["status"], reopened["resolved_at"]) == ("open", None)
    # Unassign, clear the note; an unchanged update writes nothing.
    cleared = await ok(sam, "PATCH", url, {"handled_by_user_id": None, "note": ""})
    assert (cleared["handled_by"], cleared["note"]) == (None, None)
    before = len(await audit_rows(auth, team_id))
    await ok(sam, "PATCH", url, {"status": "open"})
    assert len(await audit_rows(auth, team_id)) == before
    actions = [a for a, _ in await audit_rows(auth, team_id)]
    assert "help_request.unassigned" in actions
    bad = await send(sam, "PATCH", url, {"status": "closed"})
    assert bad.status_code == 422


# --- what Creator sends --------------------------------------------------------------------


async def test_creator_reports_are_checked_on_the_server(
    auth: AuthHarness, people: People, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _event_id, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    token = (await sign_in_creator(auth.client, daniel, team_id, clock))["access_token"]

    # No token, a wrong token: 401 with a Bearer challenge.
    for header in ("", f"Bearer pcb_{secrets.token_urlsafe(32)}"):
        async with auth.from_ip("192.0.2.30") as terminal:
            response = await terminal.client.post(
                "/api/help/creator", json=golden(), headers={"Authorization": header}
            )
        problem(response, 401, "not_signed_in")
        assert response.headers["www-authenticate"].startswith("Bearer")

    # Unknown fields are dropped, secrets anywhere in the report are removed.
    body = golden()
    body["doctor_report"]["hostname"] = "daniels-laptop"
    check = body["doctor_report"]["checks"][1]
    check["message"] = f"Gateway said: Authorization: Bearer {FAKE_TOKEN}"
    check["fix"] = "export ANTHROPIC_API_KEY=" + "sk-ant-" + secrets.token_urlsafe(24)
    check["extra"] = {"cookie": "abc"}
    made = (await creator_post(auth, token, body)).json()
    assert made["redactions"] == 2
    async with (await _db(auth)).session() as db:
        stored = (
            await db.execute(
                text("SELECT doctor_report FROM help_requests WHERE id = :i"),
                {"i": uuid.UUID(made["id"])},
            )
        ).scalar_one()
    assert "hostname" not in stored
    assert "extra" not in stored["checks"][1]
    assert stored["checks"][1]["message"] == "Gateway said: Authorization: Bearer [removed]"
    assert stored["checks"][1]["fix"] == "export ANTHROPIC_API_KEY=[removed]"

    # Not a doctor report: 422 with words for the member.
    for broken in (
        {"overall": "great", "checks": []},
        {"overall": "ok", "checks": [{"id": "Bad Id!", "status": "ok"}]},
        {"overall": "ok", "checks": "nope"},
        {"overall": "ok", "checks": [{"id": "x", "status": "ok"}] * 61},
    ):
        response = await creator_post(auth, token, {"doctor_report": broken})
        message = problem(response, 422, "invalid_doctor_report")
        assert "creator doctor --json" in message
    response = await creator_post(auth, token, {"doctor_report": golden()["doctor_report"], "x": 1})
    problem(response, 422, "invalid_request")

    # Too big: the report over its cap (422, said in KB) and a body over the cap (413).
    monkeypatch.setenv("PATHCREATORS_HELP_DOCTOR_REPORT_MAX_BYTES", "2000")
    get_settings.cache_clear()
    big = golden()
    big["doctor_report"]["checks"][0]["message"] = "x" * 1500
    message = problem(await creator_post(auth, token, big), 422, "invalid_doctor_report")
    assert "too big" in message
    huge = golden()
    huge["doctor_report"]["checks"][0]["message"] = "x" * 40_000
    problem(await creator_post(auth, token, huge), 413, "too_large")

    # The rate limit applies to Creator too, before the body is read.
    monkeypatch.setenv("PATHCREATORS_HELP_REQUESTS_PER_WINDOW", "1")
    get_settings.cache_clear()
    problem(await creator_post(auth, token, golden()), 429, "too_many_requests")


# --- retention and export (NFR-11) ---------------------------------------------------------


async def test_retention_deletes_requests_after_the_event_and_export_shows_mine(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    request_id = (await ok(leader, "POST", f"/api/help/teams/{team_id}", {"message": "hi"}))["id"]
    leader_id = uuid.UUID((await ok(leader, "GET", "/api/auth/session"))["user"]["id"])

    async with (await _db(auth)).session() as db:
        [exported] = await export_help_requests(db, leader_id)
        assert (exported["id"], exported["message"], exported["status"]) == (
            request_id,
            "hi",
            "open",
        )
        assert exported["doctor_report"] is None
        now = datetime.now(UTC)
        # The event hasn't ended: nothing goes.
        assert await delete_expired_help_requests(db, now) == 0
        # 30 days after it ends: the request goes.
        assert await delete_expired_help_requests(db, now + timedelta(days=62)) == 1
        await db.rollback()

    # Registered with the privacy feature (E14.S5).
    load_personal_data()
    assert "help.requests" in {p.name for p in policies.all()}
    assert "help_requests" in {s.name for s in sources.all()}


async def test_a_long_message_full_of_secrets_still_fits(auth: AuthHarness, people: People) -> None:
    """Scrubbing can make a text longer ("pwd=1" becomes "pwd=[removed]"): it is cut again
    afterwards, so it always fits its column."""
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    dense = " ".join(f"pwd={i % 10}" for i in range(400))[:2000]
    assert len(dense) == 2000
    made = await ok(leader, "POST", f"/api/help/teams/{team_id}", {"message": dense})
    assert len(made["message"]) <= 2000
    assert made["redactions"] > 300
    assert "pwd=1 " not in made["message"]


async def test_deleting_a_manager_pseudonymises_their_assignments(
    auth: AuthHarness, people: People
) -> None:
    """The assignment entries name managers under ``from_user_id`` / ``to_user_id``, which the
    privacy feature (E14.S5) rewrites when an account is deleted."""
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    request_id = (await ok(leader, "POST", f"/api/help/teams/{team_id}", {}))["id"]
    sam = await manager_of(auth, people, event_id)
    ruth = await manager_of(auth, people, event_id, RUTH)
    ruth_id = (await ok(ruth, "GET", "/api/auth/session"))["user"]["id"]
    sam_id = (await ok(sam, "GET", "/api/auth/session"))["user"]["id"]
    url = f"/api/help/requests/{request_id}"
    await ok(sam, "PATCH", url, {"handled_by_user_id": ruth_id})
    await ok(sam, "PATCH", url, {"handled_by_user_id": sam_id})
    assigned = [json.loads(d) for a, d in await audit_rows(auth, team_id) if a.endswith("assigned")]
    assert assigned == [
        {"from_user_id": None, "to_user_id": ruth_id},
        {"from_user_id": ruth_id, "to_user_id": sam_id},
    ]

    # Ruth stops managing the event, then deletes her account.
    async with (await _db(auth)).session() as db:
        await revoke_role(db, uuid.UUID(ruth_id), Role.EVENT_MANAGER, event_id=uuid.UUID(event_id))
        await db.commit()
        deletion = await delete_account(db, uuid.UUID(ruth_id), now=datetime.now(UTC))
        await db.commit()
    pseudonym = str(deletion.pseudonym)

    rows = await audit_rows(auth, team_id)
    assert ruth_id not in " ".join(d for _, d in rows)
    assigned = [json.loads(d) for a, d in rows if a.endswith("assigned")]
    assert assigned == [
        {"from_user_id": None, "to_user_id": pseudonym},
        {"from_user_id": pseudonym, "to_user_id": sam_id},
    ]
    # The request stays, with Sam on it.
    detail = await ok(sam, "GET", url)
    assert detail["handled_by"]["display_name"] == "Sam Manager"
