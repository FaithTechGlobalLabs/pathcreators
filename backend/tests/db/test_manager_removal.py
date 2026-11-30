"""An event manager can take someone off a team once the event has started, and a suspended
builder can't sign a new computer in (E14.S6 R-15), on a real database as the app role."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from pathcreators.domain.teams.cli import remove_member
from pathcreators.security.device.lookup import BuilderTokenVerifier
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import (
    PEPPER,
    Clock,
    approved_team,
    auth,
    clock,
    oauth_error,
    poll,
    sign_in_creator,
    start,
    token_rows,
)
from tests.db.test_team_approval import SAM, manager_of
from tests.db.test_teams_api import (
    DANIEL,
    LEADER,
    People,
    _db,
    make_event,
    ok,
    people,
    problem,
    send,
    start_event_now,
)

__all__ = ["auth", "clock", "people"]

REASON = "Joined through a leaked link; not part of this team."


async def member_ids(leader: AuthHarness, team_id: str) -> dict[str, str]:
    team = await ok(leader, "GET", f"/api/teams/{team_id}")
    return {m["display_name"]: m["user_id"] for m in team["members"]}


async def test_a_manager_removes_a_member_after_the_event_starts(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel, leader = await people(DANIEL), await people(LEADER)
    ids = await member_ids(leader, team_id)
    async with auth.from_ip("192.0.2.40") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
    verifier = BuilderTokenVerifier((await _db(auth)).session, PEPPER.encode(), ttl_seconds=0)
    assert await verifier.verify(token) is not None

    await start_event_now(auth, event_id)
    members = f"/api/teams/{team_id}/members"
    # The leader can't any more (REG-02)...
    problem(await send(leader, "DELETE", f"{members}/{ids['Daniel']}"), 409, "registration_closed")

    sam = await manager_of(auth, people, event_id)
    removal = f"{members}/{ids['Daniel']}/manager-removal"
    # ... nor can the leader use the manager's way; a manager of another event gets a 404.
    problem(await send(leader, "POST", removal, {"reason": REASON}), 403, "forbidden")
    other_event = await make_event(auth, name="Another Night")
    other = await manager_of(auth, people, other_event, email="olga.other@example.org")
    problem(await send(other, "POST", removal, {"reason": REASON}), 404, "not_found")
    # A reason is required, and the leader can't be removed this way.
    problem(await send(sam, "POST", removal, {"reason": "bye"}), 422, "reason_required")
    leader_removal = f"{members}/{ids['Lena Leader']}/manager-removal"
    problem(await send(sam, "POST", leader_removal, {"reason": REASON}), 409, "leader_cannot_leave")

    removed = await ok(sam, "POST", removal, {"reason": REASON})
    assert removed == {"team_id": team_id, "user_id": ids["Daniel"], "was_builder": True}

    # team.member_removed went through the outbox: his token is revoked, he is off the team.
    assert await verifier.verify(token) is None
    [row] = [r for r in await token_rows(auth) if str(r.user_id) == ids["Daniel"]]
    assert row.revoked_reason == "member_removed"
    assert "Daniel" not in await member_ids(leader, team_id)
    problem(await send(daniel, "GET", f"/api/teams/{team_id}"), 404, "not_found")
    async with (await _db(auth)).session() as db:
        details = (
            await db.execute(
                text(
                    "SELECT details FROM audit_events WHERE action = 'team.member_removed'"
                    " AND team_id = :t"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalar_one()
    assert (details["by"], details["reason"], details["was_builder"]) == (
        "event_manager",
        REASON,
        True,
    )


async def test_a_suspended_builder_cant_sign_in_a_new_computer(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel, leader = await people(DANIEL), await people(LEADER)
    ids = await member_ids(leader, team_id)
    sam = await manager_of(auth, people, event_id)
    access = f"/api/events/{event_id}/teams/{team_id}"
    await ok(sam, "POST", f"{access}/members/{ids['Daniel']}/suspend", {"reason": "Sharing"})

    async with auth.from_ip("192.0.2.41") as terminal:
        started = await start(terminal.client)
        code = started["user_code"]
        shown = await ok(daniel, "POST", "/api/creator/device/lookup", {"user_code": code})
        assert shown["teams"] == []
        assert [b["reason"] for b in shown["blocked"]] == ["suspended"]
        problem(
            await send(
                daniel,
                "POST",
                "/api/creator/device/approve",
                {"user_code": code, "team_id": team_id},
            ),
            403,
            "not_a_builder",
        )

        # Lifted: he can sign in again. A whole-team suspension blocks him the same way.
        await ok(sam, "POST", f"{access}/members/{ids['Daniel']}/restore", {})
        assert (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
        await ok(sam, "POST", f"{access}/suspend", {"reason": "Paused"})
        again = await start(terminal.client)
        shown = await ok(
            daniel, "POST", "/api/creator/device/lookup", {"user_code": again["user_code"]}
        )
        assert [b["reason"] for b in shown["blocked"]] == ["suspended"]


async def test_a_suspension_between_approval_and_collection_stops_the_token(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel, leader = await people(DANIEL), await people(LEADER)
    ids = await member_ids(leader, team_id)
    sam = await manager_of(auth, people, event_id)
    async with auth.from_ip("192.0.2.42") as terminal:
        started = await start(terminal.client)
        await ok(daniel, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]})
        await ok(
            daniel,
            "POST",
            "/api/creator/device/approve",
            {"user_code": started["user_code"], "team_id": team_id},
        )
        await ok(
            sam,
            "POST",
            f"/api/events/{event_id}/teams/{team_id}/members/{ids['Daniel']}/suspend",
            {"reason": "Sharing"},
        )
        clock.advance(started["interval"])
        assert oauth_error(await poll(terminal.client, started["device_code"])) == "access_denied"


async def test_a_manager_removes_a_member_from_the_terminal(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    app_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The operator path until the console has a button (R-15): the same removal, audited
    under the manager's name, with the outbox delivered before the command returns."""
    event_id, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.42") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]
    verifier = BuilderTokenVerifier((await _db(auth)).session, PEPPER.encode(), ttl_seconds=0)
    await start_event_now(auth, event_id)
    await manager_of(auth, people, event_id)
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", app_database_url)
    team = uuid.UUID(team_id)

    # Only an event manager of this event, and never the leader.
    assert await remove_member(team, DANIEL, LEADER, REASON) == 1
    assert "forbidden" in capsys.readouterr().out
    assert await remove_member(team, LEADER, SAM, REASON) == 1
    assert "leader_cannot_leave" in capsys.readouterr().out

    assert await remove_member(team, DANIEL, SAM, REASON) == 0
    assert "Removed daniel@example.org from the team (a builder)" in capsys.readouterr().out
    assert await verifier.verify(token) is None  # revoked before the command returned
    async with (await _db(auth)).session() as db:
        by = (
            await db.execute(
                text(
                    "SELECT u.email FROM audit_events a JOIN users u ON u.id = a.actor_user_id"
                    " WHERE a.action = 'team.member_removed' AND a.team_id = :t"
                ),
                {"t": team},
            )
        ).scalar_one()
    assert by == SAM
