"""/api/intake through the HTTP API on a real database, as the least-privilege app role (E05.S1).

The story demo is ``test_demo_member_fills_intake_over_two_sessions``. The browser version
(wizard, team page) is ``frontend/e2e/intake-demo.spec.ts``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.intake.devices import load_matrix
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.integrations.github import InMemoryGitHubClient
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_teams_api import (
    People,
    _db,
    accept,
    invite,
    make_event,
    ok,
    problem,
    register,
    send,
    start_event_now,
)

LEADER = "lena.leader@example.org"
MAYA = "maya@example.org"
DANIEL = "daniel@example.org"
SAM = "sam.manager@example.org"
OTHER_MANAGER = "olga.manager@example.org"
STRANGER = "stranger@example.org"

NEEDS = "I use a screen reader, and I need step-free access."


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


async def make_manager(auth: AuthHarness, email: str, event_id: str | None) -> None:
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(
            db,
            user.id,
            Role.EVENT_MANAGER,
            event_id=uuid.UUID(event_id) if event_id else None,
        )
        await db.commit()


async def team_with_members(auth: AuthHarness, people: People) -> tuple[str, str]:
    """An event and a team: Lena leads, Maya is a participant, Daniel a builder."""
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id: str = (await register(leader, event_id))["id"]
    for email in (MAYA, DANIEL):
        token = await invite(auth, leader, team_id, email)
        assert (await accept(await people(email), token)).status_code == 200
    daniel = await people(DANIEL)
    me = (await ok(daniel, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(daniel, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": True})
    return event_id, team_id


def by_name(intakes: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["display_name"]: m for m in intakes["members"]}


# --- the demo ---------------------------------------------------------------------------------


async def test_demo_member_fills_intake_over_two_sessions(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_with_members(auth, people)
    me_url = f"/api/intake/teams/{team_id}/me"
    auth.app.state.github = InMemoryGitHubClient(["daniel-pcdemo-x9"])

    # Session 1: Daniel (a builder) answers the first two steps, then stops.
    daniel = await people(DANIEL)
    fresh = await ok(daniel, "GET", me_url)
    assert fresh["status"] == "not_started"
    assert fresh["missing"] == ["skill_level", "roles", "device_os", "github_username"]
    assert fresh["is_builder"] is True
    assert fresh["editable"] is True
    await ok(daniel, "PATCH", me_url, {"skill_level": "some_experience"})
    after_two = await ok(daniel, "PATCH", me_url, {"roles": ["back_end", "design"]})
    assert after_two["status"] == "in_progress"
    assert after_two["missing"] == ["device_os", "github_username"]
    # Roles come back in a stable order, whatever order they were sent in.
    assert after_two["answers"]["roles"] == ["design", "back_end"]

    # Session 2: a new sign-in on another browser finds the saved answers.
    async with auth.from_ip("10.9.9.9") as again:
        await again.sign_in(DANIEL)
        resumed = await ok(again, "GET", me_url)
        assert resumed["answers"]["skill_level"] == "some_experience"
        assert resumed["answers"]["roles"] == ["design", "back_end"]
        assert resumed["missing"] == ["device_os", "github_username"]

        # He picks a Chromebook: saved, and flagged with what to do next (D-12).
        flagged = await ok(again, "PATCH", me_url, {"device_os": "chromebook"})
        device = flagged["answers"]["device"]
        assert device["support"] == "unsupported"
        assert "Chromebook" in device["message"]
        assert "loan laptop" in device["message"]
        # His GitHub username (E05.S2; the full story is in test_intake_github.py).
        github = await ok(again, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
        assert github["answers"]["github"]["verified"] is True
        done = await ok(again, "PATCH", me_url, {"needs": NEEDS})
        assert done["status"] == "complete"
        assert done["answers"]["needs"] == NEEDS

    # The leader writes the project summary...
    leader = await people(LEADER)
    project = await ok(
        leader,
        "PUT",
        f"/api/intake/teams/{team_id}/project",
        {"summary": "  A prayer-request app for our church's youth group.  "},
    )
    assert project["summary"] == "A prayer-request app for our church's youth group."
    assert project["can_edit"] is True

    # ...and sees everyone's intake status, with Daniel's device flagged.
    intakes = await ok(leader, "GET", f"/api/intake/teams/{team_id}/members")
    assert intakes["viewer"] == "leader"
    rows = by_name(intakes)
    assert rows["Daniel"]["status"] == "complete"
    assert rows["Daniel"]["answers"]["device"]["support"] == "unsupported"
    assert rows["Maya"]["status"] == "not_started"
    assert rows["Lena Leader"]["status"] == "not_started"
    assert intakes["counts"] == {
        "complete": 1,
        "in_progress": 0,
        "not_started": 2,
        "device_flags": 1,
    }

    # Everyone on the team can read the summary.
    maya = await people(MAYA)
    seen = await ok(maya, "GET", f"/api/intake/teams/{team_id}/project")
    assert seen["summary"].startswith("A prayer-request app")
    assert seen["can_edit"] is False


# --- privacy: support needs -------------------------------------------------------------------


async def test_needs_are_seen_only_by_the_member_the_leader_and_the_events_managers(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    await ok(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"needs": NEEDS})
    members_url = f"/api/intake/teams/{team_id}/members"

    # The member herself.
    assert (await ok(maya, "GET", f"/api/intake/teams/{team_id}/me"))["answers"]["needs"] == NEEDS

    # The leader.
    leader = await people(LEADER)
    assert by_name(await ok(leader, "GET", members_url))["Maya"]["answers"]["needs"] == NEEDS

    # A manager of this event, and a manager of every event.
    sam = await people(SAM)
    await make_manager(auth, SAM, event_id)
    sam_view = await ok(sam, "GET", members_url)
    assert sam_view["viewer"] == "manager"
    assert by_name(sam_view)["Maya"]["answers"]["needs"] == NEEDS

    # A teammate: no list of answers, and nothing about Maya anywhere they can read.
    daniel = await people(DANIEL)
    problem(await send(daniel, "GET", members_url), 403, "forbidden")
    for url in (
        f"/api/intake/teams/{team_id}/me",
        f"/api/intake/teams/{team_id}/project",
        f"/api/teams/{team_id}",
    ):
        response = await send(daniel, "GET", url)
        assert response.status_code == 200
        assert NEEDS not in response.text

    # A manager of another event, and a stranger: the team doesn't exist for them.
    other_event = await make_event(auth, name="Build Night Amman")
    olga = await people(OTHER_MANAGER)
    await make_manager(auth, OTHER_MANAGER, other_event)
    stranger = await people(STRANGER)
    for outsider in (olga, stranger):
        for url in (members_url, f"/api/intake/teams/{team_id}/project"):
            response = await send(outsider, "GET", url)
            problem(response, 404, "not_found")
            assert NEEDS not in response.text

    # Not in the audit log, whoever wrote what.
    async with (await _db(auth)).session() as db:
        dump = (
            await db.execute(
                text("SELECT coalesce(string_agg(details::text, ' '), '') FROM audit_events")
            )
        ).scalar()
    assert "screen reader" not in str(dump)


async def test_a_platform_wide_event_manager_sees_every_team(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_with_members(auth, people)
    sam = await people(SAM)
    await make_manager(auth, SAM, None)
    seen = await ok(sam, "GET", f"/api/intake/teams/{team_id}/members")
    assert len(seen["members"]) == 3
    # A manager isn't on the team, so has no intake of their own there.
    problem(await send(sam, "GET", f"/api/intake/teams/{team_id}/me"), 404, "not_found")
    # Looking is all they can do.
    response = await send(sam, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "x"})
    problem(response, 403, "forbidden")


# --- editing rules ----------------------------------------------------------------------------


async def test_each_member_edits_only_their_own(auth: AuthHarness, people: People) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    leader = await people(LEADER)
    await ok(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"skill_level": "never_built"})
    await ok(leader, "PATCH", f"/api/intake/teams/{team_id}/me", {"skill_level": "experienced"})
    rows = by_name(await ok(leader, "GET", f"/api/intake/teams/{team_id}/members"))
    assert rows["Maya"]["answers"]["skill_level"] == "never_built"
    assert rows["Lena Leader"]["answers"]["skill_level"] == "experienced"
    # There's no route to write someone else's intake.
    response = await send(leader, "PATCH", f"/api/intake/teams/{team_id}/members", {})
    assert response.status_code == 405


async def test_only_the_leader_writes_the_project_summary(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_with_members(auth, people)
    url = f"/api/intake/teams/{team_id}/project"
    maya = await people(MAYA)
    message = problem(await send(maya, "PUT", url, {"summary": "Mine"}), 403, "forbidden")
    assert message == "Only the team leader can change the project summary."
    leader = await people(LEADER)
    too_long = await send(leader, "PUT", url, {"summary": "x" * 2001})
    problem(too_long, 422, "summary_too_long")
    await ok(leader, "PUT", url, {"summary": "A food-bank finder"})
    cleared = await ok(leader, "PUT", url, {"summary": "   "})
    assert cleared["summary"] is None
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            text("SELECT action, details::text FROM audit_events WHERE team_id = :t"),
            {"t": uuid.UUID(team_id)},
        )
        entries = [(r[0], r[1]) for r in rows]
    summaries = [d for a, d in entries if a == "team.project_summary_updated"]
    assert len(summaries) == 2
    assert all("food-bank" not in d for d in summaries)


async def test_answers_are_checked(auth: AuthHarness, people: People) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    url = f"/api/intake/teams/{team_id}/me"
    assert (await send(maya, "PATCH", url, {"skill_level": "wizard"})).status_code == 422
    assert (await send(maya, "PATCH", url, {"roles": ["juggling"]})).status_code == 422
    assert (await send(maya, "PATCH", url, {"github_username": "maya"})).status_code == 422
    unknown = await send(maya, "PATCH", url, {"device_os": "toaster"})
    assert problem(unknown, 422, "unknown_device").startswith("That device isn't on our list")
    problem(await send(maya, "PATCH", url, {"needs": "x" * 1001}), 422, "needs_too_long")
    # Clearing works, and clearing everything goes back to "not started".
    await ok(maya, "PATCH", url, {"skill_level": "experienced", "roles": ["content"]})
    cleared = await ok(maya, "PATCH", url, {"skill_level": None, "roles": None, "needs": " "})
    assert cleared["status"] == "not_started"
    assert cleared["answers"]["roles"] == []
    assert cleared["answers"]["needs"] is None


async def test_participants_do_not_need_a_device(auth: AuthHarness, people: People) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    url = f"/api/intake/teams/{team_id}/me"
    done = await ok(maya, "PATCH", url, {"skill_level": "never_built", "roles": ["content"]})
    assert done["is_builder"] is False
    assert done["status"] == "complete"
    # Becoming a builder makes the device a missing answer again.
    me = (await ok(maya, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(maya, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": True})
    again = await ok(maya, "GET", url)
    assert again["status"] == "in_progress"
    assert again["missing"] == ["device_os", "github_username"]


async def test_nothing_changes_once_the_event_starts(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    leader = await people(LEADER)
    await ok(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"skill_level": "never_built"})
    await start_event_now(auth, event_id)
    seen = await ok(maya, "GET", f"/api/intake/teams/{team_id}/me")
    assert seen["editable"] is False
    assert seen["closed_because"] == "event_started"
    assert seen["answers"]["skill_level"] == "never_built"
    closed = await send(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"roles": ["design"]})
    assert "has started" in problem(closed, 409, "intake_closed")
    put = await send(leader, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "Late"})
    problem(put, 409, "intake_closed")
    project = await ok(leader, "GET", f"/api/intake/teams/{team_id}/project")
    assert project["can_edit"] is False


async def test_leaving_the_team_deletes_your_answers(auth: AuthHarness, people: People) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    await ok(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"needs": NEEDS})
    me = (await ok(maya, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(maya, "DELETE", f"/api/teams/{team_id}/members/{me}")
    async with (await _db(auth)).session() as db:
        left = await db.scalar(text("SELECT count(*) FROM intakes WHERE needs = :n"), {"n": NEEDS})
    assert left == 0
    problem(await send(maya, "GET", f"/api/intake/teams/{team_id}/me"), 404, "not_found")


async def test_csrf_is_required_to_save(auth: AuthHarness, people: People) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    response = await maya.client.patch(
        f"/api/intake/teams/{team_id}/me", json={"skill_level": "never_built"}
    )
    problem(response, 403, "csrf_failed")


# --- the device matrix is configuration -------------------------------------------------------


async def test_devices_come_from_configuration(
    auth: AuthHarness, people: People, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    shipped = await ok(maya, "GET", "/api/intake/devices")
    ids = [o["id"] for o in shipped["options"]]
    assert ids[:3] == ["macos-13-plus", "windows-10-11", "ubuntu-22-plus"]
    assert {"chromebook", "tablet", "no-laptop"} <= set(ids)
    await ok(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"device_os": "macos-13-plus"})

    # An organiser's own matrix: macOS 13 is now too old, and Chromebooks are gone.
    custom = tmp_path / "devices.yaml"
    custom.write_text(
        """
options:
  - id: macos-14-plus
    label: Mac with macOS 14 or newer
    family: macos
    support: supported
  - id: macos-13-plus
    label: Mac with macOS 13
    family: macos
    support: unsupported
    message: Creator needs macOS 14 or newer for this event.
""",
        encoding="utf-8",
    )
    from pathcreators.settings import get_settings

    monkeypatch.setenv("PATHCREATORS_INTAKE_DEVICES_FILE", str(custom))
    get_settings.cache_clear()
    load_matrix.cache_clear()
    try:
        options = (await ok(maya, "GET", "/api/intake/devices"))["options"]
        assert [o["id"] for o in options] == ["macos-14-plus", "macos-13-plus"]
        mine = await ok(maya, "GET", f"/api/intake/teams/{team_id}/me")
        assert mine["answers"]["device"]["support"] == "unsupported"
        assert mine["answers"]["device"]["message"] == (
            "Creator needs macOS 14 or newer for this event."
        )
        gone = await send(
            maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"device_os": "chromebook"}
        )
        problem(gone, 422, "unknown_device")
    finally:
        monkeypatch.delenv("PATHCREATORS_INTAKE_DEVICES_FILE")
        get_settings.cache_clear()
        load_matrix.cache_clear()


async def test_a_device_removed_from_the_matrix_reads_as_unknown(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_with_members(auth, people)
    daniel = await people(DANIEL)
    await ok(daniel, "PATCH", f"/api/intake/teams/{team_id}/me", {"device_os": "tablet"})
    async with (await _db(auth)).session() as db:
        await db.execute(text("UPDATE intakes SET device_os = 'retired-device'"))
        await db.commit()
    device = (await ok(daniel, "GET", f"/api/intake/teams/{team_id}/me"))["answers"]["device"]
    assert device["support"] == "unknown"
    assert device["message"].endswith("Pick your device again.")


async def test_signed_out_people_get_401(auth: AuthHarness) -> None:
    response = await auth.client.get("/api/intake/devices")
    assert response.status_code == 401


async def test_saving_after_the_membership_went_away_is_not_found(
    auth: AuthHarness, people: People
) -> None:
    from datetime import UTC, datetime

    from pathcreators.domain.intake.devices import device_matrix
    from pathcreators.domain.intake.service import IntakeError, save_own_intake, team_access
    from pathcreators.domain.users.service import find_user_by_email as find
    from pathcreators.security.auth.roles import Principal

    _, team_id = await team_with_members(auth, people)
    async with (await _db(auth)).session() as db:
        user = await find(db, MAYA)
        assert user is not None
        principal = Principal(
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            session_id=uuid.uuid4(),
            issuer="test",
            grants=(),
        )
        access = await team_access(db, uuid.UUID(team_id), principal)
        # She leaves in another request between the check and the save.
        async with (await _db(auth)).session() as other:
            await other.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": user.id})
            await other.commit()
        with pytest.raises(IntakeError) as info:
            await save_own_intake(
                db,
                access,
                {"skill_level": "never_built"},
                matrix=device_matrix(),
                now=datetime.now(UTC),
            )
        assert info.value.code == "not_found"


# --- review follow-ups --------------------------------------------------------------------------


async def _set_team_status(migrated_database_url: str, team_id: str, status: str) -> None:
    """Give the team a status directly (E05.S4's approval flow is tested in its own file).

    ``withdrawn`` keeps the memberships here, unlike a real withdrawal (which removes everyone):
    it stands in for any terminal status that closes intake with members still on the team."""
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(migrated_database_url)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE teams SET status = CAST(:s AS varchar),"
                " withdrawn_at = CASE WHEN CAST(:s AS varchar) = 'withdrawn' THEN now() END"
                " WHERE id = :t"
            ),
            {"s": status, "t": uuid.UUID(team_id)},
        )
    await engine.dispose()


async def test_a_rejected_team_can_fix_its_intake_like_a_pending_one(
    auth: AuthHarness, people: People, migrated_database_url: str
) -> None:
    # E05.S4's rejection email tells the leader to fix the intake and ask again.
    event_id, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    leader = await people(LEADER)
    me_url = f"/api/intake/teams/{team_id}/me"
    members_url = f"/api/intake/teams/{team_id}/members"
    await ok(maya, "PATCH", me_url, {"skill_level": "never_built", "needs": NEEDS})
    sam = await people(SAM)
    await make_manager(auth, SAM, event_id)

    await _set_team_status(migrated_database_url, team_id, "rejected")
    mine = await ok(maya, "GET", me_url)
    assert mine["editable"] is True
    assert mine["closed_because"] is None
    fixed = await ok(maya, "PATCH", me_url, {"roles": ["design"]})
    assert fixed["answers"]["roles"] == ["design"]
    project = await ok(leader, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "An app"})
    assert project["can_edit"] is True

    # Needs are seen exactly as on a pending team: the leader and the managers.
    seen = await ok(leader, "GET", members_url)
    assert seen["needs_visible"] is True
    assert by_name(seen)["Maya"]["answers"]["needs"] == NEEDS
    assert by_name(await ok(sam, "GET", members_url))["Maya"]["answers"]["needs"] == NEEDS


async def test_a_withdrawn_team_is_read_only_and_needs_go_to_managers_only(
    auth: AuthHarness, people: People, migrated_database_url: str
) -> None:
    event_id, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    leader = await people(LEADER)
    me_url = f"/api/intake/teams/{team_id}/me"
    members_url = f"/api/intake/teams/{team_id}/members"
    await ok(maya, "PATCH", me_url, {"skill_level": "never_built", "needs": NEEDS})
    await ok(leader, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "An app"})
    sam = await people(SAM)
    await make_manager(auth, SAM, event_id)

    await _set_team_status(migrated_database_url, team_id, "withdrawn")
    # Members can read their answers, needs included, but not change them.
    mine = await ok(maya, "GET", me_url)
    assert mine["editable"] is False
    assert mine["closed_because"] == "team_not_open"
    assert mine["answers"]["needs"] == NEEDS
    closed = await send(maya, "PATCH", me_url, {"roles": ["design"]})
    assert "no longer taking part" in problem(closed, 409, "intake_closed")
    project = await send(leader, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "x"})
    problem(project, 409, "intake_closed")

    # The leader still sees statuses, but not Maya's needs.
    seen = await send(leader, "GET", members_url)
    assert seen.status_code == 200
    assert NEEDS not in seen.text
    body = seen.json()
    assert body["needs_visible"] is False
    row = by_name(body)["Maya"]
    assert row["answers"]["needs"] is None
    assert row["answers"]["needs_hidden"] is True
    assert row["answers"]["skill_level"] == "never_built"

    # The event's managers still do.
    managed = await ok(sam, "GET", members_url)
    assert managed["needs_visible"] is True
    assert by_name(managed)["Maya"]["answers"]["needs"] == NEEDS


async def test_an_event_manager_on_the_team_gets_the_manager_view(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    await make_manager(auth, MAYA, event_id)
    mine = await ok(maya, "GET", f"/api/intake/teams/{team_id}/me")
    assert mine["viewer"] == "manager"
    assert mine["is_leader"] is False
    # She still fills in her own intake...
    await ok(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"skill_level": "experienced"})
    # ...sees everyone's, but isn't the leader.
    seen = await ok(maya, "GET", f"/api/intake/teams/{team_id}/members")
    assert seen["viewer"] == "manager"
    assert len(seen["members"]) == 3
    put = await send(maya, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "x"})
    problem(put, 403, "forbidden")


async def test_over_long_text_is_answered_with_plain_words(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    leader = await people(LEADER)
    for size in (1001, 5000):
        response = await send(
            maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"needs": "x" * size}
        )
        assert problem(response, 422, "needs_too_long").startswith("Use 1000 characters")
    response = await send(
        leader, "PUT", f"/api/intake/teams/{team_id}/project", {"summary": "x" * 9000}
    )
    problem(response, 422, "summary_too_long")


async def test_a_removed_device_sends_the_member_back_to_that_step(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)  # a participant
    url = f"/api/intake/teams/{team_id}/me"
    done = await ok(
        maya,
        "PATCH",
        url,
        {"skill_level": "never_built", "roles": ["design"], "device_os": "tablet"},
    )
    assert done["status"] == "complete"
    async with (await _db(auth)).session() as db:
        await db.execute(text("UPDATE intakes SET device_os = 'retired-device'"))
        await db.commit()
    again = await ok(maya, "GET", url)
    assert again["missing"] == ["device_os"]
    assert again["status"] == "in_progress"
    # Skipping the step (clearing the device) completes it again.
    cleared = await ok(maya, "PATCH", url, {"device_os": None})
    assert cleared["status"] == "complete"


async def test_other_database_rejections_are_not_reported_as_not_found(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathcreators.domain.intake import service

    _, team_id = await team_with_members(auth, people)
    maya = await people(MAYA)
    # A check that lets a bad value through: the database's own rule catches it.
    monkeypatch.setattr(service, "check_changes", lambda changes, matrix: {"skill_level": "wizard"})
    response = await send(maya, "PATCH", f"/api/intake/teams/{team_id}/me", {"skill_level": None})
    message = problem(response, 422, "answer_not_saved")
    assert message == "We couldn't save that answer. Reload the page and try again."
