"""Team boards end to end on a real database, through the HTTP API and the outbox, against the
fake Miro (E08.S1, BRN-01, BRN-02, A-6, ADR-007). Never the real Miro.

The story demo is ``test_demo_approved_team_gets_its_board_and_only_it_sees_it``: a manager
approves a team; ``team.approved`` reaches ``domain/boards/subscribers.py``; the fake Miro holds a
copy of the template that anyone with the link can edit (a visitor with no Miro account adds a
sticky note); the team page API shows the embed to the team's members and a 404 to another
team's member.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.api.team_boards import forget_board_checks
from pathcreators.domain.boards import service
from pathcreators.domain.boards.models import EventMiroBoard, TeamBoard
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.integrations.miro import MiroUnavailableError, set_team_boards
from pathcreators.outbox.models import OutboxDelivery, OutboxEvent
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_teams_api import (
    People,
    _db,
    accept,
    auth,
    join_link,
    make_event,
    ok,
    people,
    problem,
    register,
    send,
    start_event_now,
)
from tests.fakes.miro import FakeMiro

__all__ = ["auth", "people"]

MANAGER = "sam.manager@example.org"
LEADER = "lena.leader@example.org"
MAYA = "maya@example.org"
OTHER = "omar.other@example.org"
ADMIN = "ada.admin@example.org"


@pytest.fixture(autouse=True)
async def quiet_outbox(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    get_settings.cache_clear()
    yield
    await outbox.stop_scheduled_retry()
    get_settings.cache_clear()


@pytest.fixture
async def fake() -> AsyncIterator[FakeMiro]:
    fake = FakeMiro.create()
    boards = fake.team_boards()
    set_team_boards(boards)
    yield fake
    set_team_boards(None)
    await boards.client.aclose()


async def manager_of(auth: AuthHarness, people: People, event_id: str) -> AuthHarness:
    manager = await people(MANAGER)
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, MANAGER)
        assert user is not None
        await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=uuid.UUID(event_id))
        await db.commit()
    return manager


async def make_admin(auth: AuthHarness, people: People, email: str) -> AuthHarness:
    client = await people(email)
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, Role.ADMIN)
        await db.commit()
    return client


def allow_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_MIRO_MODE_ALLOWED", "board_or_frame")
    get_settings.cache_clear()


async def drain(auth: AuthHarness) -> None:
    await outbox.drain(await _db(auth))


async def approved_team(
    auth: AuthHarness, people: People, event_id: str, leader_email: str, name: str
) -> str:
    leader = await people(leader_email)
    team_id: str = (await register(leader, event_id, name))["id"]
    manager = await manager_of(auth, people, event_id)
    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    await drain(auth)
    return team_id


async def board_row(auth: AuthHarness, team_id: str) -> TeamBoard | None:
    async with (await _db(auth)).session() as db:
        return await service.board_of(db, uuid.UUID(team_id))


async def board_api(client: AuthHarness, team_id: str) -> dict[str, Any]:
    response = await send(client, "GET", f"/api/team-boards/{team_id}")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    return body


async def test_demo_approved_team_gets_its_board_and_only_it_sees_it(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id, "Lamplight"))["id"]
    maya = await people(MAYA)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200

    # Before approval: nothing in Miro, and the page says what happens next.
    pending = await board_api(maya, team_id)
    assert pending["status"] == "waiting_for_approval"
    assert pending["embed_url"] is None
    assert fake.copies() == []

    manager = await manager_of(auth, people, event_id)
    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    await drain(auth)

    # The fake Miro holds a copy of the template, shared as "anyone with the link can edit".
    [board] = fake.copies()
    assert board.name == "PathCreators — Lamplight"
    assert board.sharing["access"] == "edit"
    assert len(board.items) == len(fake.template.items)
    # A-6 (in the fake): someone with the link and no Miro account adds a sticky note.
    fake.state.visitor_adds_sticky_note(board.id, "Our first idea")

    # Members see the embed and the "Open in Miro" link.
    for member in (leader, maya):
        seen = await board_api(member, team_id)
        assert seen["status"] == "ready"
        assert seen["mode"] == "board_per_team"
        assert seen["embed_url"] == (
            f"https://miro.com/app/live-embed/{board.id}/?embedAutoplay=true"
        )
        assert seen["view_link"] == f"https://miro.com/app/board/{board.id}/"
        assert seen["problem"] is None
        assert seen["can_replace"] is (member is leader)
    # The event manager sees it too (organiser).
    assert (await board_api(manager, team_id))["status"] == "ready"

    # Another team's member gets the same 404 as for a team that doesn't exist (BRN-02).
    other_team = await approved_team(auth, people, event_id, OTHER, "Lumen")
    other = await people(OTHER)
    for missing in (team_id, str(uuid.uuid4())):
        response = await send(other, "GET", f"/api/team-boards/{missing}")
        assert response.status_code == 404
        assert board.id not in response.text
    theirs = await board_api(other, other_team)
    assert theirs["status"] == "ready"
    assert board.id not in str(theirs)
    assert len(fake.copies()) == 2

    # Signed out: 401.
    async with auth.from_ip("10.9.9.9") as stranger:
        assert (await send(stranger, "GET", f"/api/team-boards/{team_id}")).status_code == 401

    async with (await _db(auth)).session() as db:
        delivered = (
            await db.scalars(
                select(OutboxDelivery.subscriber)
                .join(OutboxEvent, OutboxEvent.id == OutboxDelivery.outbox_event_id)
                .where(OutboxEvent.team_id == uuid.UUID(team_id))
                .where(OutboxDelivery.subscriber.like("team-board-%"))
            )
        ).all()
        actions = (
            await db.execute(
                text(
                    "SELECT action FROM audit_events WHERE team_id = :t"
                    " AND action LIKE 'team_board.%' ORDER BY seq"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalars()
        assert list(delivered) == ["team-board-create"]
        assert list(actions) == ["team_board.created"]


async def test_a_board_deleted_or_unshared_in_miro_reads_as_gone(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    """#17: the embed would show Miro's own error page; the API says what happened instead."""
    event_id = await make_event(auth)
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    [board] = fake.copies()
    leader = await people(LEADER)
    forget_board_checks()
    assert (await board_api(leader, team_id))["status"] == "ready"

    # Link sharing turned off in Miro.
    board.sharing["access"] = "private"
    forget_board_checks()
    unshared = await board_api(leader, team_id)
    assert unshared["status"] == "failed"
    assert unshared["embed_url"] is None
    assert unshared["view_link"] is None
    assert "deleted or its link sharing was turned off" in unshared["message"]
    assert unshared["problem"] is None  # the reason is for event managers
    manager = await manager_of(auth, people, event_id)
    assert (await board_api(manager, team_id))["problem"] is not None

    # Deleted in Miro.
    board.sharing["access"] = "edit"
    del fake.state.boards[board.id]
    forget_board_checks()
    assert (await board_api(leader, team_id))["status"] == "failed"

    # Miro down: no false alarm.
    fake.state.boards[board.id] = board
    forget_board_checks()
    fake.fail_next("server_error", method="GET", count=10)
    assert (await board_api(leader, team_id))["status"] == "ready"


async def test_withdraw_archives_and_turns_off_the_link(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    [board] = fake.copies()
    await ok(await people(LEADER), "POST", f"/api/teams/{team_id}/withdraw")
    await drain(auth)
    row = await board_row(auth, team_id)
    assert row is not None
    assert row.state == "archived"
    assert row.archived_at is not None
    assert board.sharing["access"] == "private"
    assert board.id in fake.state.boards  # kept, not deleted (archive decision, service.py)
    # Nobody is on a withdrawn team, so nobody can read it any more.
    gone = await send(await people(LEADER), "GET", f"/api/team-boards/{team_id}")
    assert gone.status_code == 404


async def test_reject_after_approval_archives_and_reapproval_reopens(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    [board] = fake.copies()
    manager = await people(MANAGER)
    await ok(manager, "POST", f"/api/teams/{team_id}/reject", {"reason": "Duplicate team"})
    await drain(auth)
    leader = await people(LEADER)
    closed = await board_api(leader, team_id)
    assert closed["status"] == "closed"
    assert closed["embed_url"] is None
    assert board.sharing["access"] == "private"

    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    await drain(auth)
    reopened = await board_api(leader, team_id)
    assert reopened["status"] == "ready"
    assert board.sharing["access"] == "edit"
    assert len(fake.copies()) == 1, "the same board comes back, with the team's work"


async def test_ensure_is_idempotent_and_a_retry_never_makes_a_second_board(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = uuid.UUID((await register(leader, event_id, "Lamplight"))["id"])
    database = await _db(auth)
    async with database.session() as db:
        await db.execute(text("UPDATE teams SET status = 'approved' WHERE id = :t"), {"t": team_id})
        await db.commit()

    # Attempt 1 makes the board in Miro, then the transaction is lost (the dispatcher died
    # before committing): Miro has a board the database doesn't know about.
    async with database.session() as db:
        await service.ensure_board(db, team_id, attempt=service.Attempt(1, final=False))
        await db.rollback()
    assert len(fake.copies()) == 1
    assert await board_row(auth, str(team_id)) is None

    # Attempt 2 finds that board (by name and its team marker) instead of copying again.
    async with database.session() as db:
        row = await service.ensure_board(db, team_id, attempt=service.Attempt(2, final=False))
        await db.commit()
    assert row is not None
    assert row.state == "ready"
    assert row.miro_board_id == fake.copies()[0].id
    # And once ready, running again calls Miro not at all.
    calls = len(fake.state.requests)
    async with database.session() as db:
        await service.ensure_board(db, team_id)
        await db.commit()
    assert len(fake.state.requests) == calls
    assert len(fake.copies()) == 1


async def test_retryable_errors_retry_then_fail_on_the_last_attempt(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = uuid.UUID((await register(leader, event_id, "Lamplight"))["id"])
    database = await _db(auth)
    async with database.session() as db:
        await db.execute(text("UPDATE teams SET status = 'approved' WHERE id = :t"), {"t": team_id})
        await db.commit()

    fake.fail_next("server_error", method="PUT", count=2)
    async with database.session() as db:
        with pytest.raises(MiroUnavailableError):
            await service.ensure_board(db, team_id, attempt=service.Attempt(1, final=False))
        await db.rollback()
    async with database.session() as db:
        row = await service.ensure_board(db, team_id, attempt=service.Attempt(8, final=True))
        await db.commit()
    assert row is not None
    assert row.state == "failed"
    assert row.last_error == "Miro had a server error (503)"
    member_view = await board_api(leader, team_id=str(team_id))
    assert member_view["status"] == "failed"
    assert member_view["problem"] is None  # the reason is for organisers
    manager = await manager_of(auth, people, event_id)
    assert (await board_api(manager, str(team_id)))["problem"] == "Miro had a server error (503)"

    # The cause is gone: sync (here its building block) makes the board.
    async with database.session() as db:
        assert await service.teams_needing_boards(db, event_id=uuid.UUID(event_id)) == [team_id]
        row = await service.ensure_board(db, team_id)
        await db.commit()
    assert row is not None
    assert row.state == "ready"
    assert len(fake.copies()) == 1


async def test_a_bad_token_fails_at_once(auth: AuthHarness, people: People, fake: FakeMiro) -> None:
    fake.state.token = "rotated"  # the server's token no longer matches
    event_id = await make_event(auth)
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    row = await board_row(auth, team_id)
    assert row is not None
    assert row.state == "failed"
    assert row.last_error is not None
    assert "miro_access_token" in row.last_error


async def test_not_configured_then_sync(
    auth: AuthHarness, people: People, fake: FakeMiro, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_team_boards(None)
    monkeypatch.delenv("PATHCREATORS_MIRO_TEMPLATE_BOARD_ID", raising=False)
    get_settings.cache_clear()
    event_id = await make_event(auth)
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    row = await board_row(auth, team_id)
    assert row is not None
    assert row.state == "not_configured"
    assert (await board_api(await people(LEADER), team_id))["status"] == "not_set_up"

    # Go-live: Miro is set up, then `python -m pathcreators.domain.boards sync`.
    set_team_boards(fake.team_boards())
    from pathcreators.domain.boards.cli import sync

    assert await sync(await _db(auth), uuid.UUID(event_id)) == 0
    row = await board_row(auth, team_id)
    assert row is not None
    assert row.state == "ready"


async def test_frame_mode_is_an_admin_only_server_fallback(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_id = await make_event(auth)
    manager = await manager_of(auth, people, event_id)
    admin = await make_admin(auth, people, ADMIN)
    frame = {"miro_mode": "frame_per_team"}
    url = f"/api/events/{event_id}"
    # Off on this server (the default): nobody can choose it.
    assert (await ok(manager, "GET", url))["miro_frame_mode_allowed"] is False
    problem(await send(admin, "PATCH", url, frame), 409, "frame_mode_off")
    allow_frames(monkeypatch)
    assert (await ok(manager, "GET", "/api/events/defaults"))["miro_frame_mode_allowed"] is True
    # Allowed: still admins only, and only before AI access opens.
    problem(await send(manager, "PATCH", url, frame), 403, "admins_only")
    assert (await ok(admin, "PATCH", url, frame))["miro_mode"] == "frame_per_team"
    # Going back to a board per team is always safer, so a manager may.
    assert (await ok(manager, "PATCH", url, {"miro_mode": "board_per_team"}))["miro_mode"] == (
        "board_per_team"
    )
    await start_event_now(auth, event_id)
    locked = await send(admin, "PATCH", url, frame)
    assert locked.status_code == 409
    assert locked.json()["detail"]["code"] == "event_locked"


async def test_frame_mode_one_shared_board_a_frame_per_team(
    auth: AuthHarness, people: People, fake: FakeMiro, monkeypatch: pytest.MonkeyPatch
) -> None:
    allow_frames(monkeypatch)
    event_id = await make_event(auth)
    admin = await make_admin(auth, people, ADMIN)
    changed = await ok(admin, "PATCH", f"/api/events/{event_id}", {"miro_mode": "frame_per_team"})
    assert changed["miro_mode"] == "frame_per_team"

    a = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    b = await approved_team(auth, people, event_id, OTHER, "Lumen")
    [shared] = fake.copies()
    assert shared.name == "PathCreators — Build Night Beirut"
    assert shared.sharing["access"] == "edit"
    frames = {
        i.data["title"].split(" [ref ")[0]: i.id
        for i in shared.items.values()
        if "[ref " in str(i.data.get("title"))
    }
    assert set(frames) == {"Lamplight", "Lumen"}

    seen = await board_api(await people(LEADER), a)
    assert seen["mode"] == "frame_per_team"
    assert seen["can_replace"] is False  # a frame's link is the whole event's
    assert seen["embed_url"].endswith(f"&moveToWidget={frames['Lamplight']}")
    assert (await board_api(await people(OTHER), b))["embed_url"].endswith(
        f"&moveToWidget={frames['Lumen']}"
    )
    problem(
        await send(await people(LEADER), "POST", f"/api/team-boards/{a}/replace"),
        409,
        "shared_board",
    )
    async with (await _db(auth)).session() as db:
        shared_row = (await db.scalars(select(EventMiroBoard))).one()
        assert shared_row.miro_board_id == shared.id
        assert shared_row.frames == 2

    # Withdrawing in frame mode deletes the team's frame and what is in it; the shared board
    # stays open for the other teams.
    sticky = fake.state.visitor_adds_sticky_note(shared.id, "idea", frame_id=frames["Lamplight"])
    await ok(await people(LEADER), "POST", f"/api/teams/{a}/withdraw")
    await drain(auth)
    assert shared.sharing["access"] == "edit"
    assert frames["Lamplight"] not in shared.items
    assert sticky.id not in shared.items
    assert frames["Lumen"] in shared.items
    row = await board_row(auth, a)
    assert row is not None
    assert row.state == "archived"
    assert row.miro_frame_id is None


async def test_frame_events_fall_back_to_boards_when_the_server_disallows_it(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    async with (await _db(auth)).session() as db:
        await db.execute(
            text("UPDATE events SET miro_mode = 'frame_per_team' WHERE id = :e"),
            {"e": uuid.UUID(event_id)},
        )
        await db.commit()
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    [board] = fake.copies()
    assert board.name == "PathCreators — Lamplight"
    assert (await board_api(await people(LEADER), team_id))["mode"] == "board_per_team"


async def test_a_failed_archive_is_never_recorded_as_archived(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    team_id = await approved_team(auth, people, event_id, LEADER, "Lamplight")
    [board] = fake.copies()
    async with (await _db(auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'rejected', decision_reason = 'x' WHERE id = :t"),
            {"t": uuid.UUID(team_id)},
        )
        await db.commit()
    fake.fail_next("server_error", method="PATCH", count=10)
    async with (await _db(auth)).session() as db:
        with pytest.raises(MiroUnavailableError):
            await service.archive_board(db, uuid.UUID(team_id), attempt=service.Attempt(1, False))
        await db.rollback()
    async with (await _db(auth)).session() as db:
        row = await service.archive_board(db, uuid.UUID(team_id), attempt=service.Attempt(8, True))
        await db.commit()
    assert row is not None
    assert row.state == "archive_failed"
    assert row.last_error == "Couldn't close the board: Miro had a server error (503)"
    assert board.sharing["access"] == "edit"  # the link still works: we say so, not "archived"
    leader_view = await board_api(await people(LEADER), team_id)
    assert leader_view["status"] == "closed"
    assert leader_view["embed_url"] is None

    # Miro is back: sync closes it.
    fake.state.faults.clear()
    from pathcreators.domain.boards.cli import sync

    assert await sync(await _db(auth), uuid.UUID(event_id)) == 0
    row = await board_row(auth, team_id)
    assert row is not None
    assert row.state == "archived"
    assert board.sharing["access"] == "private"


async def test_the_leader_can_replace_the_link(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id, "Lamplight"))["id"]
    maya = await people(MAYA)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200
    manager = await manager_of(auth, people, event_id)
    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    await drain(auth)
    [old] = fake.copies()
    fake.state.visitor_adds_sticky_note(old.id, "our idea")

    # Only the leader: a member gets 403, another team 404, signed-out 401.
    problem(await send(maya, "POST", f"/api/team-boards/{team_id}/replace"), 403, "forbidden")
    other = await people(OTHER)
    problem(await send(other, "POST", f"/api/team-boards/{team_id}/replace"), 404, "not_found")

    # Miro is down: nothing changes.
    fake.fail_next("server_error", method="PUT")
    failed = await send(leader, "POST", f"/api/team-boards/{team_id}/replace")
    problem(failed, 503, "miro_unavailable")
    assert (await board_api(leader, team_id))["view_link"].endswith(f"/{old.id}/")

    replaced = await ok(leader, "POST", f"/api/team-boards/{team_id}/replace")
    new = fake.state.boards[replaced["view_link"].split("/app/board/")[1].rstrip("/")]
    assert new.id != old.id
    assert new.copied_from == old.id
    assert any(i.data.get("content") == "our idea" for i in new.items.values())
    assert new.sharing["access"] == "edit"
    assert old.sharing["access"] == "private"  # the old link stops working
    assert (await board_api(maya, team_id))["embed_url"] == (
        f"https://miro.com/app/live-embed/{new.id}/?embedAutoplay=true"
    )
    async with (await _db(auth)).session() as db:
        actions = (
            await db.execute(
                text(
                    "SELECT action FROM audit_events WHERE team_id = :t"
                    " AND action LIKE 'team_board.%' ORDER BY seq"
                ),
                {"t": uuid.UUID(team_id)},
            )
        ).scalars()
        assert list(actions) == ["team_board.created", "team_board.replaced"]


async def test_a_late_approval_event_for_a_rejected_team_makes_nothing(
    auth: AuthHarness, people: People, fake: FakeMiro
) -> None:
    """A retried ``team.approved`` that arrives after the team was rejected re-reads the status."""
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = uuid.UUID((await register(leader, event_id, "Lamplight"))["id"])
    async with (await _db(auth)).session() as db:
        await db.execute(text("UPDATE teams SET status = 'rejected' WHERE id = :t"), {"t": team_id})
        await db.commit()
        assert await service.ensure_board(db, team_id) is None
        assert await service.archive_board(db, team_id) is None  # nothing to archive
    assert fake.copies() == []


async def test_event_api_miro_mode(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    manager = await manager_of(auth, people, event_id)
    event = await ok(manager, "GET", f"/api/events/{event_id}")
    assert event["miro_mode"] == "board_per_team"
    bad = await send(manager, "PATCH", f"/api/events/{event_id}", {"miro_mode": "whiteboard"})
    assert bad.status_code == 422
