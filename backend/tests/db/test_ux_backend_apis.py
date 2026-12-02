"""The X-10 backend APIs on a real database, as the least-privilege app role: event counts,
"Your teams" with the next step, the join preview's avatars, members' GitHub avatars, the
team's help requests, your Creator sign-ins, and the home dashboard."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import (
    Clock,
    approved_team,
    auth,
    clock,
    me,
    sign_in_creator,
)
from tests.db.test_team_approval import SAM, manager_of, team_with_builder
from tests.db.test_teams_api import (
    DANIEL,
    GRACE,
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
    start_event_now,
)

__all__ = ["auth", "clock", "people"]


async def owner_sql(url: str, sql: str, **params: Any) -> None:
    """Write as the database owner, for state the app role never writes from these APIs."""
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.execute(text(sql), params)
    await engine.dispose()


async def end_event(auth: AuthHarness, event_id: str) -> None:
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = now() - interval '10 hours',"
                " window_opens_at = now() - interval '10 hours',"
                " build_starts_at = now() - interval '9 hours',"
                " window_closes_at = now() - interval '5 hours',"
                " ends_at = now() - interval '4 hours' WHERE id = :id"
            ),
            {"id": uuid.UUID(event_id)},
        )
        await db.commit()


async def user_id(auth: AuthHarness, email: str) -> uuid.UUID:
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        return user.id


# --- 1. event counts -----------------------------------------------------------------------


async def test_event_counts_for_its_managers_only(auth: AuthHarness, people: People) -> None:
    event_id, lamplight = await team_with_builder(auth, people)  # pending: Lena + Daniel
    sam = await manager_of(auth, people, event_id)
    maya = await people(MAYA)
    bridge = (await register(maya, event_id, "Bridge Words"))["id"]
    await ok(sam, "POST", f"/api/teams/{bridge}/approve", {})
    grace = await people(GRACE)
    gone = (await register(grace, event_id, "Gone"))["id"]
    await ok(grace, "POST", f"/api/teams/{gone}/withdraw")
    daniel = await people(DANIEL)
    await ok(daniel, "POST", f"/api/help/teams/{lamplight}", {"message": "Docker won't start"})

    event = await ok(sam, "GET", f"/api/events/{event_id}")
    assert event["counts"] == {
        "teams": {"pending": 1, "approved": 1, "rejected": 0, "withdrawn": 1},
        "members": 3,  # Lena, Daniel, Maya; Grace's team was withdrawn
        "builders": 1,
        "attention": {
            "pending_approvals": 1,
            "open_help_requests": 1,
            "unassigned_help_requests": 1,
            "total": 2,
        },
    }
    [listed] = await ok(sam, "GET", "/api/events")
    assert listed["counts"] == event["counts"]

    # Participants never get an event's counts: no list, no event.
    assert await ok(daniel, "GET", "/api/events") == []
    problem(await send(daniel, "GET", f"/api/events/{event_id}"), 403, "forbidden")


# --- 2. your teams -------------------------------------------------------------------------


async def test_your_teams_live_first_with_intake_and_next_step(
    auth: AuthHarness, people: People
) -> None:
    lena = await people(LEADER)
    upcoming = await make_event(auth, name="Upcoming")
    live = await make_event(auth, name="Live", starts_in=timedelta(days=3))
    past = await make_event(auth, name="Past", starts_in=timedelta(days=4))
    teams = {}
    for event_id, name in ((upcoming, "Soon"), (live, "Now"), (past, "Then")):
        teams[name] = (await register(lena, event_id, name))["id"]
    await start_event_now(auth, live)
    await end_event(auth, past)

    mine = await ok(lena, "GET", "/api/teams/mine")
    assert [(t["name"], t["event_phase"]) for t in mine] == [
        ("Now", "live"),
        ("Soon", "upcoming"),
        ("Then", "past"),
    ]
    now, soon, then = mine
    assert soon["my_intake"] == {
        "status": "not_started",
        "step": 1,
        "steps": 2,
        "next_field": "skill_level",
        "editable": True,
    }
    assert soon["next_action"] == {
        "kind": "start_intake",
        "label": "Start your intake",
        "href": f"/teams/{teams['Soon']}/intake",
    }
    # Live: the intake can't change any more; the team still waits for its manager.
    assert now["my_intake"]["editable"] is False
    assert now["next_action"]["kind"] == "await_approval"
    assert then["next_action"] == {
        "kind": "view_team",
        "label": "View your team",
        "href": f"/teams/{teams['Then']}",
    }
    assert {t["my_role"] for t in mine} == {"leader"}

    await ok(lena, "PATCH", f"/api/intake/teams/{teams['Soon']}/me", {"skill_level": "experienced"})
    [_, soon, _] = await ok(lena, "GET", "/api/teams/mine")
    assert (soon["my_intake"]["status"], soon["my_intake"]["step"]) == ("in_progress", 2)
    assert soon["next_action"]["label"] == "Finish your intake (step 2 of 2)"
    await ok(lena, "PATCH", f"/api/intake/teams/{teams['Soon']}/me", {"roles": ["design"]})
    [_, soon, _] = await ok(lena, "GET", "/api/teams/mine")
    assert soon["my_intake"]["status"] == "complete"
    assert soon["next_action"]["kind"] == "await_approval"


async def test_a_builder_has_four_required_answers(auth: AuthHarness, people: People) -> None:
    await team_with_builder(auth, people)
    [team] = await ok(await people(DANIEL), "GET", "/api/teams/mine")
    assert (team["is_builder"], team["my_role"]) == (True, "member")
    assert (team["my_intake"]["step"], team["my_intake"]["steps"]) == (1, 4)


# --- 3. join preview -----------------------------------------------------------------------


async def test_join_preview_shows_status_and_initials(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth, max_team_size=2)
    lena = await people(LEADER)
    team_id = (await register(lena, event_id))["id"]
    token = await join_link(lena, team_id)

    await auth.refresh_csrf()  # signed out: the join page before sign-in
    preview = (await auth.post("/api/teams/invites/preview", {"token": token})).json()
    assert preview["team_status"] == "pending"
    assert preview["member_avatars"] == [{"initials": "LL", "is_leader": True}]
    assert (preview["members"], preview["full"]) == (1, False)
    assert "display_name" not in str(preview["member_avatars"])

    assert (await accept(await people(DANIEL), token)).status_code == 200
    preview = (await auth.post("/api/teams/invites/preview", {"token": token})).json()
    assert [a["is_leader"] for a in preview["member_avatars"]] == [True, False]
    assert (preview["members"], preview["full"]) == (2, True)


# --- 4. members' GitHub avatars ------------------------------------------------------------


async def test_members_show_only_verified_github_accounts(
    auth: AuthHarness, people: People, migrated_database_url: str
) -> None:
    _, team_id = await team_with_builder(auth, people)
    lena = await people(LEADER)
    for email, login, verified in (
        (DANIEL, "daniel-pcdemo-x9", True),
        (LEADER, "lena-typo", False),
    ):
        await owner_sql(
            migrated_database_url,
            "INSERT INTO intakes (membership_id, github_username, github_user_id,"
            " github_verified) SELECT id, :login, :gid, :v FROM memberships"
            " WHERE user_id = :u AND team_id = :t",
            login=login,
            gid=secrets.randbelow(10**9) + 1 if verified else None,
            v=verified,
            u=await user_id(auth, email),
            t=uuid.UUID(team_id),
        )
    team = await ok(lena, "GET", f"/api/teams/{team_id}")
    by_role = {m["role"]: m for m in team["members"]}
    assert by_role["member"]["github_username"] == "daniel-pcdemo-x9"
    assert by_role["member"]["avatar_url"] == "https://github.com/daniel-pcdemo-x9.png"
    assert by_role["leader"]["github_username"] is None  # typed, never verified
    assert by_role["leader"]["avatar_url"] is None
    assert by_role["leader"]["initials"] == "LL"


# --- 5. the team's help requests -----------------------------------------------------------


async def test_team_help_requests_keep_each_persons_words_private(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    lena, daniel = await people(LEADER), await people(DANIEL)
    asked = await ok(daniel, "POST", f"/api/help/teams/{team_id}", {"message": "My key leaked?"})
    await ok(lena, "POST", f"/api/help/teams/{team_id}", {"message": "Deploy is red"})
    sam = await manager_of(auth, people, event_id)
    await ok(
        sam,
        "PATCH",
        f"/api/help/requests/{asked['id']}",
        {"handled_by_user_id": str(await user_id(auth, SAM)), "note": "Rotating it now, Daniel"},
    )

    seen = await ok(lena, "GET", f"/api/help/teams/{team_id}")
    assert seen["counts"] == {"open": 1, "in_progress": 1, "unresolved": 2}
    first, second = seen["requests"]
    assert (first["status"], first["mine"], first["message"]) == ("open", True, "Deploy is red")
    assert (second["status"], second["mine"]) == ("in_progress", False)
    assert second["message"] is None  # Daniel's words stay his
    assert second["note"] is None
    assert second["raised_by"]["display_name"]
    assert second["handled_by"]["display_name"]
    assert "doctor_report" not in second

    own = (await ok(daniel, "GET", f"/api/help/teams/{team_id}"))["requests"]
    assert [(r["mine"], r["note"]) for r in own] == [
        (False, None),
        (True, "Rotating it now, Daniel"),
    ]
    badge = await ok(daniel, "GET", f"/api/help/teams/{team_id}/count")
    assert badge == {"team_id": team_id, "open": 1, "in_progress": 1, "unresolved": 2}

    await ok(sam, "PATCH", f"/api/help/requests/{asked['id']}", {"status": "resolved"})
    assert len((await ok(lena, "GET", f"/api/help/teams/{team_id}"))["requests"]) == 1
    every = await ok(lena, "GET", f"/api/help/teams/{team_id}?include_resolved=true")
    assert [r["status"] for r in every["requests"]] == ["open", "resolved"]
    assert (await ok(lena, "GET", f"/api/help/teams/{team_id}/count"))["unresolved"] == 1

    # Not on the team (the event's manager included): as if it didn't exist.
    for url in (f"/api/help/teams/{team_id}", f"/api/help/teams/{team_id}/count"):
        problem(await send(sam, "GET", url), 404, "not_found")
        problem(await send(await people(MAYA), "GET", url), 404, "not_found")
    async with auth.from_ip("192.0.2.99") as signed_out:
        assert (await signed_out.client.get(f"/api/help/teams/{team_id}")).status_code == 401


# --- 6. your Creator sign-ins --------------------------------------------------------------


async def test_list_and_revoke_your_own_creator_sign_ins(
    auth: AuthHarness, people: People, clock: Clock, migrated_database_url: str
) -> None:
    event_id, team_id = await approved_team(auth, people)
    daniel, lena = await people(DANIEL), await people(LEADER)
    async with auth.from_ip("192.0.2.10") as terminal:
        token = (await sign_in_creator(terminal.client, daniel, team_id, clock))["access_token"]

        listed = (await ok(daniel, "GET", "/api/creator/sign-ins"))["sign_ins"]
        [sign_in] = listed
        assert sign_in["device_name"] == "daniels-laptop"
        assert sign_in["client_name"] == "Creator 0.1.0 on Linux (amd64)"
        assert sign_in["team"]["id"] == team_id
        assert sign_in["event_id"] == event_id
        assert (sign_in["active"], sign_in["last_used_at"]) == (True, None)
        assert "token" not in str(listed).replace("token_id", "")

        seen_at = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=3)
        await owner_sql(
            migrated_database_url,
            "INSERT INTO token_network_sightings (token_id, event_id, team_id, network_ref,"
            " family, minute, requests) VALUES (:k, :e, :t, :n, 4, :m, 3)",
            k=uuid.UUID(sign_in["id"]),
            e=uuid.UUID(event_id),
            t=uuid.UUID(team_id),
            n=secrets.token_hex(16),
            m=seen_at,
        )
        [sign_in] = (await ok(daniel, "GET", "/api/creator/sign-ins"))["sign_ins"]
        assert datetime.fromisoformat(sign_in["last_used_at"]) == seen_at

        # Only the builder's own: someone else sees none and can't revoke it.
        assert (await ok(lena, "GET", "/api/creator/sign-ins"))["sign_ins"] == []
        url = f"/api/creator/sign-ins/{sign_in['id']}"
        problem(await send(lena, "DELETE", url), 404, "not_found")
        assert (await me(terminal.client, token)).status_code == 200
        no_csrf = await daniel.client.delete(url)
        problem(no_csrf, 403, "csrf_failed")

        left = await ok(daniel, "DELETE", url)
        assert left == {"sign_ins": []}
        assert (await me(terminal.client, token)).status_code == 401
        assert await ok(daniel, "DELETE", url) == {"sign_ins": []}  # again: nothing changes

    async with (await _db(auth)).session() as db:
        rows = (
            await db.execute(
                text(
                    "SELECT details->>'reason', details->>'via' FROM audit_events"
                    " WHERE action = 'builder_token.revoked' AND target_id = :k"
                ),
                {"k": sign_in["id"]},
            )
        ).all()
    assert [tuple(r) for r in rows] == [("signed_out", "web")]


# --- 7. home -------------------------------------------------------------------------------


async def test_home_for_a_builder_on_a_live_event(
    auth: AuthHarness, people: People, migrated_database_url: str
) -> None:
    event_id, team_id = await approved_team(auth, people)
    await start_event_now(auth, event_id)
    # Approval made the team's quota from the event's defaults; the gateway has used 90 % of
    # its tokens and none of its budget, so tokens are the limit that binds.
    await owner_sql(
        migrated_database_url,
        "UPDATE team_quotas SET token_limit = 1000, used_tokens = 900, used_micros = 0,"
        " used_requests = 0 WHERE team_id = :t AND service = 'ai'",
        t=uuid.UUID(team_id),
    )
    daniel = await people(DANIEL)
    response = await daniel.client.get("/api/me/home")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, max-age=15"
    home = response.json()
    assert (home["role"], home["other_teams"], home["managed_events"]) == ("builder", 0, None)
    team = home["team"]
    assert (team["id"], team["event_phase"], team["status"]) == (team_id, "live", "approved")
    assert team["next_action"]["kind"] == "connect_creator"
    strip = team["status_strip"]
    assert strip["deploy"] == {"state": "never_deployed", "app_url": None, "finished_at": None}
    assert strip["environment"] == {"state": "waiting", "ready": False}
    assert strip["ai"]["status"] == "near_limit"
    assert (strip["ai"]["limiting"], strip["ai"]["percent_used"]) == ("tokens", 90)
    assert strip["ai"]["limiting_label"] == "your team's AI tokens"
    assert strip["window"]["state"] == "open"
    assert datetime.fromisoformat(strip["window"]["closes_at"]) > datetime.now(UTC)

    # Unchanged: 304 with no body.
    again = await daniel.client.get(
        "/api/me/home", headers={"If-None-Match": response.headers["etag"]}
    )
    assert (again.status_code, again.content) == (304, b"")

    lena = await ok(await people(LEADER), "GET", "/api/me/home")
    assert (lena["role"], lena["team"]["my_role"]) == ("leader", "leader")


async def test_home_for_managers_admins_and_newcomers(auth: AuthHarness, people: People) -> None:
    event_id, _ = await team_with_builder(auth, people)
    other = await make_event(auth, name="Elsewhere")
    sam = await manager_of(auth, people, event_id)

    home = await ok(sam, "GET", "/api/me/home")
    assert (home["role"], home["team"]) == ("manager", None)
    [managed] = home["managed_events"]
    assert (managed["id"], managed["phase"], managed["status"]) == (
        event_id,
        "upcoming",
        "upcoming",
    )
    assert managed["counts"]["attention"]["pending_approvals"] == 1
    assert managed["href"] == f"/events/{event_id}"

    root = await people("root@example.org")
    async with (await _db(auth)).session() as db:
        await grant_role(db, await user_id(auth, "root@example.org"), Role.ADMIN)
        await db.commit()
    admin_home = await ok(root, "GET", "/api/me/home")
    assert admin_home["role"] == "admin"
    assert {e["id"] for e in admin_home["managed_events"]} == {event_id, other}

    newcomer = await ok(await people(MAYA), "GET", "/api/me/home")
    assert newcomer == {
        "role": "newcomer",
        "team": None,
        "other_teams": 0,
        "managed_events": None,
    }
    async with auth.from_ip("192.0.2.98") as signed_out:
        assert (await signed_out.client.get("/api/me/home")).status_code == 401


async def test_home_after_a_withdrawal(auth: AuthHarness, people: People) -> None:
    lena = await people(LEADER)
    gone = (await register(lena, await make_event(auth, name="A")))["id"]
    await ok(lena, "POST", f"/api/teams/{gone}/withdraw")  # its members leave it
    home = await ok(lena, "GET", "/api/me/home")
    assert (home["role"], home["team"], home["other_teams"]) == ("newcomer", None, 0)
    kept = (await register(lena, await make_event(auth, name="B")))["id"]
    home = await ok(lena, "GET", "/api/me/home")
    assert (home["role"], home["team"]["id"], home["other_teams"]) == ("leader", kept, 0)
