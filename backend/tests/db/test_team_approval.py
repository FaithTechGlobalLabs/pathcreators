"""Team approval through the HTTP API on a real database, as the app role (E05.S4, D-11).

The story demo is ``test_demo_manager_approves_and_builders_get_access``: a team registers, the
event manager approves it, the leader gets the email, a ``team.approved`` outbox row is
dispatched to a subscriber, and the member's builder role becomes active.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.outbox.models import OutboxDelivery, OutboxEvent
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db.test_teams_api import (
    DANIEL,
    GRACE,
    LEADER,
    MAYA,
    People,
    _db,
    accept,
    auth,
    join_link,
    mails_to,
    make_event,
    ok,
    people,
    problem,
    register,
    send,
    start_event_now,
)

__all__ = ["auth", "people"]  # fixtures shared with the teams tests

SAM = "sam.manager@example.org"
DECISIONS = ("team.approved", "team.rejected", "team.withdrawn")
TEAM_EVENTS = (*DECISIONS, "team.member_left", "team.member_removed", "team.builder_changed")


class Recorder:
    """A test subscriber: remembers every domain event it is handed."""

    def __init__(self) -> None:
        self.events: list[outbox.DomainEvent] = []

    async def __call__(self, db: AsyncSession, event: outbox.DomainEvent) -> None:
        self.events.append(event)

    def for_team(
        self, team_id: str, type_: str | None = None, *, types: tuple[str, ...] = DECISIONS
    ) -> list[outbox.DomainEvent]:
        return [
            e
            for e in self.events
            if e.payload.get("team_id") == team_id
            and (e.type == type_ if type_ is not None else e.type in types)
        ]


@pytest.fixture
def recorder() -> Iterator[Recorder]:
    rec = Recorder()
    name = f"test-recorder-{uuid.uuid4().hex[:8]}"
    outbox.register_subscriber(name, TEAM_EVENTS, rec)
    yield rec
    outbox.unregister_subscriber(name)


@pytest.fixture(autouse=True)
async def quiet_outbox(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """No start-up drain racing the test (one test turns it back on), no retry timer left."""
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    get_settings.cache_clear()
    yield
    await outbox.stop_scheduled_retry()


async def manager_of(auth: AuthHarness, people: People, event_id: str, email: str = SAM) -> Any:
    client = await people(email)
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=uuid.UUID(event_id))
        await db.commit()
    return client


async def admin(auth: AuthHarness, people: People, email: str = "root@example.org") -> Any:
    client = await people(email)
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, Role.ADMIN)
        await db.commit()
    return client


async def is_builder(client: AuthHarness, event_id: str) -> bool:
    response = await client.client.get(f"/test/events/{event_id}/builder")
    assert response.status_code in (200, 403), response.text
    return response.status_code == 200


async def outbox_rows(
    auth: AuthHarness, team_id: str, types: tuple[str, ...] = DECISIONS
) -> list[OutboxEvent]:
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            select(OutboxEvent)
            .where(OutboxEvent.team_id == uuid.UUID(team_id), OutboxEvent.type.in_(types))
            .order_by(OutboxEvent.seq)
        )
        return list(rows.scalars().all())


async def delivered_to(auth: AuthHarness, outbox_id: uuid.UUID) -> list[str]:
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            select(OutboxDelivery.subscriber).where(OutboxDelivery.outbox_event_id == outbox_id)
        )
        return sorted(rows.scalars().all())


async def audit_rows(auth: AuthHarness, team_id: str) -> list[tuple[str, str, Any]]:
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            text(
                "SELECT action, coalesce(actor_name, actor_type), details FROM audit_events"
                " WHERE team_id = :t ORDER BY seq"
            ),
            {"t": uuid.UUID(team_id)},
        )
        return [(r[0], r[1], r[2]) for r in rows]


async def team_with_builder(auth: AuthHarness, people: People, **event: Any) -> tuple[str, str]:
    """An event and a pending team: Lena leads, Daniel joined and builds with Claude Code."""
    event_id = await make_event(auth, **event)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    daniel = await people(DANIEL)
    assert (await accept(daniel, await join_link(leader, team_id))).status_code == 200
    me = (await ok(daniel, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(daniel, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": True})
    return event_id, team_id


# --- the demo ------------------------------------------------------------------------------


async def test_demo_manager_approves_and_builders_get_access(
    auth: AuthHarness, people: People, recorder: Recorder
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    daniel = await people(DANIEL)
    assert await is_builder(daniel, event_id) is False, "pending: the builder flag grants nothing"

    sam = await manager_of(auth, people, event_id)
    listing = await ok(sam, "GET", f"/api/teams/events/{event_id}")
    assert listing["approved"] == 0
    assert listing["pending"] == 1
    assert listing["auto_approve_teams"] is False
    assert listing["decisions_open"] is True
    [row] = listing["teams"]
    assert (row["id"], row["status"], row["leader_name"]) == (team_id, "pending", "Lena Leader")
    assert (row["members"], row["builders"]) == (2, 1)

    approved = await ok(
        sam, "POST", f"/api/teams/{team_id}/approve", {"reason": "  Welcome aboard! "}
    )
    assert approved["status"] == "approved"
    assert approved["decided_by_name"] == "Sam Manager"
    assert approved["decision_reason"] == "Welcome aboard!"
    assert approved["auto_approved"] is False

    # The leader gets the email, with the manager's note and a link to the team page.
    [mail] = [m for m in mails_to(auth, LEADER) if "approved" in m.subject]
    assert mail.subject == "Your team for Build Night Beirut is approved"
    assert "Lamplight" in mail.text
    assert "Welcome aboard!" in mail.text
    assert f"/teams/{team_id}" in mail.text
    assert "Welcome aboard!" in (mail.html or "")

    # The team.approved outbox row was written with the decision and dispatched (after the
    # response) to the subscriber.
    [row_out] = await outbox_rows(auth, team_id)
    assert row_out.type == "team.approved"
    assert row_out.dispatched_at is not None
    assert row_out.attempts == 1
    assert row_out.payload["mode"] == "manual"
    assert row_out.payload["previous_status"] == "pending"
    assert row_out.payload["event_id"] == event_id
    assert row_out.payload["team_status"] == "approved"
    assert row_out.aggregate_type == "team"
    assert str(row_out.aggregate_id) == team_id
    # A snapshot of the team's people, so E06 can hand out builder tokens from the event alone.
    ids = {
        m["display_name"]: m["user_id"]
        for m in (await ok(daniel, "GET", f"/api/teams/{team_id}"))["members"]
    }
    assert sorted(row_out.payload["member_user_ids"]) == sorted(ids.values())
    assert row_out.payload["builder_user_ids"] == [ids["Daniel"]]
    assert any(name.startswith("test-recorder-") for name in await delivered_to(auth, row_out.id))
    [event] = recorder.for_team(team_id)
    assert event.type == "team.approved"
    assert event.id == row_out.id

    # Daniel's builder role is now active; the leader is not a builder.
    assert await is_builder(daniel, event_id) is True
    assert await is_builder(await people(LEADER), event_id) is False

    # Audited, with who decided and why.
    action, actor, details = (await audit_rows(auth, team_id))[-1]
    assert (action, actor) == ("team.approved", "user")
    assert details == {"previous_status": "pending", "mode": "manual", "reason": "Welcome aboard!"}

    # The team page shows the decision to the team.
    seen = await ok(daniel, "GET", f"/api/teams/{team_id}")
    assert seen["status"] == "approved"
    assert seen["decision_reason"] == "Welcome aboard!"
    assert seen["decided_at"] is not None


# --- rejecting ----------------------------------------------------------------------------


async def test_reject_needs_a_reason_and_tells_the_leader(
    auth: AuthHarness, people: People, recorder: Recorder
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)
    url = f"/api/teams/{team_id}/reject"
    problem(await send(sam, "POST", url, {}), 422, "reason_required")
    problem(await send(sam, "POST", url, {"reason": "  no  "}), 422, "reason_required")
    problem(await send(sam, "POST", url, {"reason": "x" * 501}), 422, "reason_too_long")
    assert await outbox_rows(auth, team_id) == []

    reason = "Your project summary is empty.\nAdd what you plan to build, then ask me again."
    rejected = await ok(sam, "POST", url, {"reason": reason})
    assert rejected["status"] == "rejected"
    assert rejected["decision_reason"] == reason

    [mail] = mails_to(auth, LEADER)[-1:]
    assert mail.subject == "Your team for Build Night Beirut wasn't approved"
    assert "Your project summary is empty." in mail.text
    assert "Add what you plan to build" in mail.text

    [row] = await outbox_rows(auth, team_id)
    assert (row.type, row.dispatched_at is not None) == ("team.rejected", True)
    assert [e.type for e in recorder.for_team(team_id)] == ["team.rejected"]
    assert await is_builder(await people(DANIEL), event_id) is False

    action, _, details = (await audit_rows(auth, team_id))[-1]
    assert action == "team.rejected"
    assert details["reason"] == reason
    # Rejected again: nothing to do.
    problem(await send(sam, "POST", url, {"reason": reason}), 409, "already_rejected")


async def test_rejecting_an_approved_team_takes_the_builder_role_back(
    auth: AuthHarness, people: People, recorder: Recorder
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)
    daniel = await people(DANIEL)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    assert await is_builder(daniel, event_id) is True
    await ok(sam, "POST", f"/api/teams/{team_id}/reject", {"reason": "Duplicate registration."})
    assert await is_builder(daniel, event_id) is False
    assert [e.type for e in recorder.for_team(team_id)] == ["team.approved", "team.rejected"]
    assert recorder.for_team(team_id)[1].payload["previous_status"] == "approved"
    # ...and the manager can change their mind again.
    again = await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    assert again["decision_reason"] is None
    assert await is_builder(daniel, event_id) is True


async def test_rejected_teams_free_their_place_but_approval_respects_max_teams(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth, max_teams=1)
    first = (await register(await people(LEADER), event_id))["id"]
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{first}/reject", {"reason": "Not a real team, sorry."})
    # The rejected team doesn't count, so another can register and be approved...
    second = (await register(await people(GRACE), event_id, "Beacon"))["id"]
    await ok(sam, "POST", f"/api/teams/{second}/approve", {})
    # ...after which the first can't be approved: the event is full.
    full = await send(sam, "POST", f"/api/teams/{first}/approve", {})
    assert "as many approved teams as it can take (1)" in problem(full, 409, "event_full")


async def test_two_managers_approving_the_last_place_at_once(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth, max_teams=2)
    a = (await register(await people(LEADER), event_id, "Alpha"))["id"]
    b = (await register(await people(GRACE), event_id, "Bravo"))["id"]
    async with (await _db(auth)).session() as db:  # the manager lowers the limit afterwards
        await db.execute(
            text("UPDATE events SET max_teams = 1 WHERE id = :e"), {"e": uuid.UUID(event_id)}
        )
        await db.commit()
    sam = await manager_of(auth, people, event_id)
    kim = await manager_of(auth, people, event_id, "kim.manager@example.org")
    results = await asyncio.gather(
        send(sam, "POST", f"/api/teams/{a}/approve", {}),
        send(kim, "POST", f"/api/teams/{b}/approve", {}),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    listing = await ok(sam, "GET", f"/api/teams/events/{event_id}")
    assert listing["approved"] == 1


# --- auto-approve ---------------------------------------------------------------------------


async def test_auto_approve_up_to_max_teams(
    auth: AuthHarness, people: People, recorder: Recorder
) -> None:
    event_id = await make_event(auth, max_teams=2)
    sam = await manager_of(auth, people, event_id)
    # A pending team from before auto-approve was switched on stays with the manager.
    early = (await register(await people("early@example.org"), event_id, "Early"))["id"]
    changed = await ok(sam, "PATCH", f"/api/events/{event_id}", {"auto_approve_teams": True})
    assert changed["auto_approve_teams"] is True
    event_audit = await ok(sam, "GET", f"/api/events/{event_id}/audit")
    assert event_audit["entries"][0]["details"]["changed"] == {
        "auto_approve_teams": {"from": False, "to": True}
    }

    team = await register(await people(LEADER), event_id)
    assert team["status"] == "approved"
    assert team["decided_at"] is not None
    # Only approved teams fill the event (E14.S6 R-13): the early pending one doesn't, so a
    # third team is approved too, and then the event is full.
    third = await register(await people(GRACE), event_id, "Third")
    assert third["status"] == "approved"
    fourth = await send(
        await people(DANIEL), "POST", "/api/teams", {"event_id": event_id, "name": "Fourth"}
    )
    problem(fourth, 409, "event_full")

    listing = await ok(sam, "GET", f"/api/teams/events/{event_id}")
    by_id = {t["id"]: t for t in listing["teams"]}
    assert by_id[early]["status"] == "pending"
    assert by_id[team["id"]]["auto_approved"] is True
    assert by_id[team["id"]]["decided_by_name"] is None
    assert (listing["approved"], listing["pending"]) == (2, 1)

    [row] = await outbox_rows(auth, team["id"])
    assert row.type == "team.approved"
    assert row.payload["mode"] == "auto"
    assert row.payload["decided_by_user_id"] is None
    assert row.dispatched_at is not None
    assert len(recorder.for_team(team["id"], "team.approved")) == 1

    actions = await audit_rows(auth, team["id"])
    assert [(a, actor) for a, actor, _ in actions] == [
        ("team.registered", "user"),
        ("team.approved", "auto-approve"),
    ]
    # No email for an auto-approval: the leader sees it as they register.
    assert not [m for m in mails_to(auth, LEADER) if "approved" in m.subject]


# --- who may decide, and when ---------------------------------------------------------------


async def test_only_the_events_managers_and_admins_decide(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    leader, daniel, grace = await people(LEADER), await people(DANIEL), await people(GRACE)
    url = f"/api/teams/{team_id}/approve"
    problem(await send(grace, "POST", url, {}), 404, "not_found")
    problem(await send(leader, "POST", url, {}), 403, "forbidden")
    problem(await send(daniel, "POST", url, {}), 403, "forbidden")
    problem(await send(grace, "POST", f"/api/teams/{uuid.uuid4()}/approve", {}), 404, "not_found")
    other = await manager_of(auth, people, await make_event(auth), "other.manager@example.org")
    problem(await send(other, "POST", url, {}), 404, "not_found")

    # The list: managers of this event only.
    listing = f"/api/teams/events/{event_id}"
    assert (await send(leader, "GET", listing)).status_code == 403
    assert (await send(other, "GET", listing)).status_code == 403

    # No CSRF token, no decision.
    root = await admin(auth, people)
    no_csrf = await root.client.post(url, json={})
    problem(no_csrf, 403, "csrf_failed")
    assert (await ok(root, "POST", url, {}))["status"] == "approved"
    assert (await ok(root, "GET", listing))["approved"] == 1
    problem(await send(root, "POST", url, {}), 409, "already_approved")


async def test_decisions_stop_when_the_event_ends_and_never_touch_withdrawn_teams(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)
    # During the event (registration closed) a manager can still approve.
    await start_event_now(auth, event_id)
    assert (await ok(sam, "POST", f"/api/teams/{team_id}/approve", {}))["status"] == "approved"
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE events SET starts_at = now() - interval '4 hours',"
                " window_opens_at = now() - interval '4 hours',"
                " build_starts_at = now() - interval '3 hours',"
                " window_closes_at = now() - interval '2 minutes',"
                " ends_at = now() - interval '1 minute' WHERE id = :e"
            ),
            {"e": uuid.UUID(event_id)},
        )
        await db.commit()
    ended = await send(sam, "POST", f"/api/teams/{team_id}/reject", {"reason": "Too late now."})
    problem(ended, 409, "event_ended")
    assert (await ok(sam, "GET", f"/api/teams/events/{event_id}"))["decisions_open"] is False

    other_event = await make_event(auth)
    grace = await people(GRACE)
    gone = (await register(grace, other_event, "Gone"))["id"]
    await ok(grace, "POST", f"/api/teams/{gone}/withdraw")
    kim = await manager_of(auth, people, other_event, "kim.manager@example.org")
    problem(await send(kim, "POST", f"/api/teams/{gone}/approve", {}), 409, "team_withdrawn")


async def test_withdrawal_emits_team_withdrawn(
    auth: AuthHarness, people: People, recorder: Recorder
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    await ok(await people(LEADER), "POST", f"/api/teams/{team_id}/withdraw")
    rows = await outbox_rows(auth, team_id)
    assert [r.type for r in rows] == ["team.approved", "team.withdrawn"]
    assert all(r.dispatched_at is not None for r in rows)
    withdrawn = recorder.for_team(team_id, "team.withdrawn")[0]
    assert withdrawn.payload["previous_status"] == "approved"
    assert len(withdrawn.payload["member_user_ids"]) == 2
    listing = await ok(sam, "GET", f"/api/teams/events/{event_id}")
    assert [t["status"] for t in listing["teams"]] == ["withdrawn"]


async def test_a_failed_decision_email_does_not_undo_the_decision(
    auth: AuthHarness, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathcreators.integrations.email import EmailDeliveryError

    event_id, team_id = await team_with_builder(auth, people)
    sam = await manager_of(auth, people, event_id)

    async def broken(*_: Any, **__: Any) -> None:
        raise EmailDeliveryError("smtp down")

    monkeypatch.setattr(auth.runtime.email, "send_template", broken)
    assert (await ok(sam, "POST", f"/api/teams/{team_id}/approve", {}))["status"] == "approved"
    [row] = await outbox_rows(auth, team_id)
    assert row.dispatched_at is not None


# --- the outbox -----------------------------------------------------------------------------


@pytest.fixture
def fast_retries(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("PATHCREATORS_OUTBOX_RETRY_BASE_SECONDS", "0.05")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def database(auth: AuthHarness) -> Database:
    return await _db(auth)


async def _emit(database: Database, type_: str) -> uuid.UUID:
    async with database.session() as db:
        row = await outbox.emit(db, type_, payload={"n": 1, "at": uuid.UUID(int=1)})
        await db.commit()
        return row.id


async def _db_now(database: Database) -> datetime:
    """The database's clock now. Tests with 50 ms retries dispatch "as of" this moment, so a
    retry can't come due during the same ``dispatch_due`` call however slow the machine is
    (on a loaded run, delivering the other events took longer than the backoff, and the
    retry ran in the first call: the flake E05.S3 fixed)."""
    async with database.session() as db:
        moment = await db.scalar(select(func.clock_timestamp()))
    assert isinstance(moment, datetime)
    return moment


async def _row(database: Database, outbox_id: uuid.UUID) -> OutboxEvent:
    async with database.session() as db:
        row = await db.get(OutboxEvent, outbox_id)
        assert row is not None
        return row


async def test_a_failing_subscriber_is_retried_alone_then_given_up_on(
    database: Database, fast_retries: None
) -> None:
    type_ = f"test.flaky_{uuid.uuid4().hex[:8]}"
    good: list[uuid.UUID] = []
    calls = 0

    async def ok_handler(db: AsyncSession, event: outbox.DomainEvent) -> None:
        good.append(event.id)

    async def bad_handler(db: AsyncSession, event: outbox.DomainEvent) -> None:
        nonlocal calls
        calls += 1
        await db.execute(text("SELECT 1"))
        raise RuntimeError(f"upstream said no (attempt {event.attempt})")

    outbox.register_subscriber(f"{type_}-ok".replace(".", "-"), [type_], ok_handler)
    outbox.register_subscriber(f"{type_}-bad".replace(".", "-"), [type_], bad_handler)
    try:
        outbox_id = await _emit(database, type_)
        t0 = await _db_now(database)
        first = await outbox.dispatch_due(database, now=t0)
        assert first.retrying >= 1
        row = await _row(database, outbox_id)
        assert (row.attempts, row.dispatched_at, row.failed_at) == (1, None, None)
        assert row.last_error is not None
        assert "RuntimeError: upstream said no (attempt 1)" in row.last_error
        assert row.payload == {"n": 1, "at": "00000000-0000-0000-0000-000000000001"}
        assert good == [outbox_id]

        # Not due yet: nothing happens. Once due, only the failing subscriber runs again.
        await outbox.dispatch_due(database, now=t0)
        assert calls == 1
        for year in (2998, 2999):  # each time, after the backoff
            await outbox.dispatch_due(database, now=row.next_attempt_at.replace(year=year))
        row = await _row(database, outbox_id)
        assert calls == 3
        assert good == [outbox_id], "a subscriber that succeeded is never run again"
        assert row.failed_at is not None, "given up after outbox_max_attempts"
        assert row.dispatched_at is None
    finally:
        outbox.unregister_subscriber(f"{type_}-ok".replace(".", "-"))
        outbox.unregister_subscriber(f"{type_}-bad".replace(".", "-"))


async def test_the_in_process_dispatcher_keeps_retrying_by_itself(
    database: Database, fast_retries: None
) -> None:
    type_ = f"test.once_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    seen: list[int] = []

    async def fails_twice(db: AsyncSession, event: outbox.DomainEvent) -> None:
        seen.append(event.attempt)
        if event.attempt < 3:
            raise ConnectionError("try again")

    outbox.register_subscriber(name, [type_], fails_twice)
    try:
        outbox_id = await _emit(database, type_)
        await outbox.after_commit(database)
        assert seen == [1]
        for _ in range(150):  # retries ~50 ms, then ~100 ms later: the timer chains
            if (await _row(database, outbox_id)).dispatched_at is not None:
                break
            await asyncio.sleep(0.02)
        assert seen == [1, 2, 3]
        assert (await _row(database, outbox_id)).dispatched_at is not None
    finally:
        outbox.unregister_subscriber(name)


async def test_an_event_from_a_rolled_back_transaction_never_exists(database: Database) -> None:
    type_ = f"test.rolled_{uuid.uuid4().hex[:8]}"
    async with database.session() as db:
        row = await outbox.emit(db, type_, payload={})
        await db.flush()
        await db.rollback()
    async with database.session() as db:
        assert await db.get(OutboxEvent, row.id) is None


async def test_the_job_runner_can_take_over_the_trigger(database: Database) -> None:
    calls: list[Database] = []

    async def enqueue(db: Database) -> None:
        calls.append(db)

    outbox.set_dispatch_trigger(enqueue)
    try:
        await outbox.after_commit(database)
    finally:
        outbox.set_dispatch_trigger(None)
    assert calls == [database]


async def test_a_subscriber_that_hangs_times_out_and_is_retried(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_SUBSCRIBER_TIMEOUT_SECONDS", "0.05")
    get_settings.cache_clear()
    type_ = f"test.hangs_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")

    async def hangs(db: AsyncSession, event: outbox.DomainEvent) -> None:
        await asyncio.sleep(5)

    outbox.register_subscriber(name, [type_], hangs)
    try:
        outbox_id = await _emit(database, type_)
        await outbox.dispatch_due(database)
        row = await _row(database, outbox_id)
        assert row.dispatched_at is None
        assert row.last_error is not None
        assert "TimeoutError" in row.last_error
    finally:
        outbox.unregister_subscriber(name)
        get_settings.cache_clear()
    # Without the subscriber, the retry has nothing left to do: the event is dispatched.
    await outbox.dispatch_due(database, now=row.next_attempt_at)
    assert (await _row(database, outbox_id)).dispatched_at is not None


# --- hardening: membership events, rejected teams, auto-approve races --------------------


async def test_membership_changes_are_domain_events(
    auth: AuthHarness, people: People, recorder: Recorder
) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    leader, daniel = await people(LEADER), await people(DANIEL)
    ids = {
        m["display_name"]: m["user_id"]
        for m in (await ok(leader, "GET", f"/api/teams/{team_id}"))["members"]
    }
    maya = await people(MAYA)
    assert (await accept(maya, await join_link(leader, team_id))).status_code == 200
    maya_id = (await ok(maya, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(
        leader, "PATCH", f"/api/teams/{team_id}/members/{ids['Daniel']}", {"is_builder": False}
    )
    await ok(daniel, "DELETE", f"/api/teams/{team_id}/members/{ids['Daniel']}")
    await ok(leader, "DELETE", f"/api/teams/{team_id}/members/{maya_id}")

    membership = ("team.builder_changed", "team.member_left", "team.member_removed")
    got = [(e.type, e.payload) for e in recorder.for_team(team_id, types=membership)]
    # The first builder change is Daniel marking himself in team_with_builder (the recorder
    # fixture was already listening).
    assert [t for t, _ in got] == [
        "team.builder_changed",
        "team.builder_changed",
        "team.member_left",
        "team.member_removed",
    ]
    assert got[0][1]["user_id"] == ids["Daniel"]
    assert got[0][1]["is_builder"] is True
    assert got[1][1]["is_builder"] is False
    assert (got[2][1]["user_id"], got[2][1]["was_builder"]) == (ids["Daniel"], False)
    assert got[3][1]["user_id"] == maya_id
    assert all(p["team_status"] == "pending" and p["event_id"] == event_id for _, p in got)
    rows = await outbox_rows(auth, team_id, membership)
    assert [r.seq for r in rows] == sorted(r.seq for r in rows)
    assert all(r.dispatched_at is not None for r in rows)


async def test_rejected_teams_take_no_new_members(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await team_with_builder(auth, people)
    leader = await people(LEADER)
    token = await join_link(leader, team_id)
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/reject", {"reason": "Not a real team, sorry."})

    message = problem(
        await send(leader, "POST", f"/api/teams/{team_id}/invites", {"email": MAYA}),
        409,
        "team_rejected",
    )
    assert "didn't approve this team" in message
    # Said to the leader, who can see the reason: not "ask the team leader" (#3).
    assert "you can't invite anyone new" in message
    assert "Ask the team leader" not in message
    message = problem(
        await send(leader, "POST", f"/api/teams/{team_id}/join-link"), 409, "team_rejected"
    )
    assert "Ask the team leader" not in message
    maya = await people(MAYA)
    preview = await send(maya, "POST", "/api/teams/invites/preview", {"token": token})
    assert "Ask the team leader" in problem(preview, 409, "team_rejected")
    problem(await accept(maya, token), 409, "team_rejected")
    # Approved again, the old link works again.
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    assert (await accept(maya, token)).status_code == 200


async def test_auto_approve_holds_when_teams_register_at_once(
    auth: AuthHarness, people: People
) -> None:
    event_id = await make_event(auth, max_teams=2)
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "PATCH", f"/api/events/{event_id}", {"auto_approve_teams": True})
    clients = [await people(f"racer{i}@example.org") for i in range(5)]
    results = await asyncio.gather(
        *(
            send(c, "POST", "/api/teams", {"event_id": event_id, "name": f"Racer {i}"})
            for i, c in enumerate(clients)
        )
    )
    assert sorted(r.status_code for r in results) == [201, 201, 409, 409, 409]
    assert [r.json()["status"] for r in results if r.status_code == 201] == [
        "approved",
        "approved",
    ]
    listing = await ok(sam, "GET", f"/api/teams/events/{event_id}")
    assert (listing["approved"], listing["pending"]) == (2, 0)


# --- hardening: leases, concurrency, ordering, crashes ------------------------------------


async def _emit_for(
    database: Database, type_: str, aggregate: uuid.UUID, **payload: Any
) -> uuid.UUID:
    async with database.session() as db:
        row = await outbox.emit(db, type_, payload=payload, aggregate=("thing", aggregate))
        await db.commit()
        return row.id


async def test_two_dispatchers_never_deliver_twice_and_a_slow_event_blocks_nobody(
    database: Database,
) -> None:
    type_ = f"test.race_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    calls: list[uuid.UUID] = []
    finished: dict[uuid.UUID, float] = {}
    loop = asyncio.get_running_loop()

    async def handler(db: AsyncSession, event: outbox.DomainEvent) -> None:
        calls.append(event.id)
        if event.payload.get("slow"):
            await asyncio.sleep(0.4)
        finished[event.id] = loop.time()

    outbox.register_subscriber(name, [type_], handler)
    try:
        slow = await _emit_for(database, type_, uuid.uuid4(), slow=True)
        fast = [await _emit_for(database, type_, uuid.uuid4()) for _ in range(4)]
        await asyncio.gather(outbox.dispatch_due(database), outbox.dispatch_due(database))
        mine = [c for c in calls if c in {slow, *fast}]
        assert sorted(mine) == sorted([slow, *fast]), "each event exactly once"
        # The slow event's lease didn't hold the others: they finished before it did.
        assert all(finished[f] < finished[slow] for f in fast)
        for outbox_id in (slow, *fast):
            row = await _row(database, outbox_id)
            assert (row.attempts, row.claimed_until) == (1, None)
            assert row.dispatched_at is not None
    finally:
        outbox.unregister_subscriber(name)


async def test_events_of_one_aggregate_are_delivered_in_order(
    database: Database, fast_retries: None
) -> None:
    type_ = f"test.order_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    seen: list[str] = []

    async def handler(db: AsyncSession, event: outbox.DomainEvent) -> None:
        if event.payload["n"] == "x1" and event.attempt == 1:
            raise ConnectionError("not yet")
        seen.append(event.payload["n"])

    outbox.register_subscriber(name, [type_], handler)
    x, y = uuid.uuid4(), uuid.uuid4()
    try:
        x1 = await _emit_for(database, type_, x, n="x1")
        x2 = await _emit_for(database, type_, x, n="x2")
        await _emit_for(database, type_, y, n="y1")
        await outbox.dispatch_due(database, now=await _db_now(database))
        # x1 failed and waits for its retry; x2 waits behind it; y1 went ahead.
        assert seen == ["y1"]
        assert (await _row(database, x2)).attempts == 0
        retry_at = (await _row(database, x1)).next_attempt_at
        await outbox.dispatch_due(database, now=retry_at)
        assert seen == ["y1", "x1", "x2"]
    finally:
        outbox.unregister_subscriber(name)


class Crash(BaseException):
    """Stands in for the process dying while a subscriber runs."""


async def test_a_crash_counts_as_an_attempt_and_a_poison_event_ends_up_failed(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_MAX_ATTEMPTS", "2")
    get_settings.cache_clear()
    type_ = f"test.poison_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    calls = 0

    async def poison(db: AsyncSession, event: outbox.DomainEvent) -> None:
        nonlocal calls
        calls += 1
        raise Crash

    outbox.register_subscriber(name, [type_], poison)
    try:
        outbox_id = await _emit(database, type_)
        with pytest.raises(Crash):
            await outbox.dispatch_due(database)
        row = await _row(database, outbox_id)
        assert (row.attempts, row.dispatched_at, row.failed_at) == (1, None, None)
        assert row.claimed_until is not None, "still leased to the dispatcher that died"
        # Nobody else touches it while the lease lasts...
        await outbox.dispatch_due(database)
        assert calls == 1
        # ...then it is claimed again, and crashes again: attempt 2.
        with pytest.raises(Crash):
            await outbox.dispatch_due(database, now=row.claimed_until)
        row = await _row(database, outbox_id)
        assert row.attempts == 2
        assert row.last_error is not None
        assert "never finished" in row.last_error
        # Out of attempts: marked failed without running it a third time.
        assert row.claimed_until is not None
        await outbox.dispatch_due(database, now=row.claimed_until)
        row = await _row(database, outbox_id)
        assert calls == 2
        assert row.failed_at is not None
        assert row.claimed_until is None
    finally:
        outbox.unregister_subscriber(name)
        get_settings.cache_clear()


async def test_next_retry_ignores_events_held_back_behind_a_retry(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathcreators.outbox.dispatcher import next_retry_in

    monkeypatch.setenv("PATHCREATORS_OUTBOX_RETRY_BASE_SECONDS", "30")
    monkeypatch.setenv("PATHCREATORS_OUTBOX_MAX_ATTEMPTS", "3")
    get_settings.cache_clear()

    type_ = f"test.held_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")

    async def fails(db: AsyncSession, event: outbox.DomainEvent) -> None:
        raise ConnectionError("down")

    outbox.register_subscriber(name, [type_], fails)
    x = uuid.uuid4()
    try:
        first = await _emit_for(database, type_, x)
        await _emit_for(database, type_, x)
        await outbox.dispatch_due(database)
        delay = await next_retry_in(database)
        # Not 0 (the held-back event is "due" but can't run): the retry's own backoff.
        assert delay is not None
        assert 20 < delay.total_seconds() <= 30
        row = await _row(database, first)
        await outbox.dispatch_due(database, now=row.next_attempt_at)
        await outbox.dispatch_due(database, now=row.next_attempt_at.replace(year=2999))
    finally:
        outbox.unregister_subscriber(name)
    # Clean up: nothing listens any more, so both are dispatched (or failed).
    await outbox.dispatch_due(database, now=row.next_attempt_at.replace(year=3000))


# --- start-up, shutdown, replay and the CLI ------------------------------------------------


async def test_the_api_drains_the_outbox_at_start_up(
    auth: AuthHarness, migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from asgi_lifespan import LifespanManager
    from pydantic import SecretStr

    from pathcreators.app import create_app
    from pathcreators.db.settings import DatabaseSettings

    type_ = f"test.boot_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    seen: list[uuid.UUID] = []

    async def handler(db: AsyncSession, event: outbox.DomainEvent) -> None:
        seen.append(event.id)

    database = await _db(auth)
    outbox.register_subscriber(name, [type_], handler)
    try:
        outbox_id = await _emit(database, type_)  # left behind: nobody triggered dispatch
        monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "true")
        get_settings.cache_clear()
        app = create_app(
            database_settings=DatabaseSettings(database_url=SecretStr(migrated_database_url))
        )
        async with LifespanManager(app):
            drain = app.state.outbox_startup_drain
            assert drain is not None
            # Wait for the drain itself (not for the subscriber to have run: the event is
            # finished after that), however slow the machine is.
            async with asyncio.timeout(60):
                await asyncio.shield(drain)
        assert drain.done()
        assert outbox_id in seen
        assert (await _row(database, outbox_id)).dispatched_at is not None
    finally:
        outbox.unregister_subscriber(name)


async def test_shutdown_lets_the_start_up_drain_finish(
    auth: AuthHarness, migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopping the API while the start-up drain runs a slow subscriber waits for the event to
    be finished (not cut off between its subscriber and its finish)."""
    from asgi_lifespan import LifespanManager
    from pydantic import SecretStr

    from pathcreators.app import create_app
    from pathcreators.db.settings import DatabaseSettings

    type_ = f"test.slowboot_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    started = asyncio.Event()

    async def slow(db: AsyncSession, event: outbox.DomainEvent) -> None:
        started.set()
        await asyncio.sleep(0.3)

    database = await _db(auth)
    outbox.register_subscriber(name, [type_], slow)
    try:
        outbox_id = await _emit(database, type_)
        monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "true")
        get_settings.cache_clear()
        app = create_app(
            database_settings=DatabaseSettings(database_url=SecretStr(migrated_database_url))
        )
        async with LifespanManager(app):
            async with asyncio.timeout(60):
                await started.wait()
        assert app.state.outbox_startup_drain.done()
        assert (await _row(database, outbox_id)).dispatched_at is not None
    finally:
        outbox.unregister_subscriber(name)


async def test_shutdown_cancels_the_retry_timer(database: Database) -> None:
    from datetime import timedelta

    from fastapi import FastAPI

    from pathcreators.outbox import dispatcher
    from pathcreators.outbox.lifespan import outbox_lifespan

    async with outbox_lifespan(FastAPI()):
        dispatcher._schedule_retry(database, timedelta(seconds=30))
        timer = dispatcher._retry_task
        assert timer is not None
    await asyncio.sleep(0)
    assert timer.cancelled()
    assert dispatcher._retry_task is None


async def test_replay_hands_past_events_to_a_new_subscriber(database: Database) -> None:
    from datetime import UTC, datetime, timedelta

    from pathcreators.outbox.replay import ReplayError, replay

    type_ = f"test.replay_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    since = datetime.now(UTC) - timedelta(minutes=1)
    old = [await _emit(database, type_) for _ in range(2)]
    await outbox.dispatch_due(database)  # dispatched while nobody listened
    seen: list[uuid.UUID] = []

    async def late(db: AsyncSession, event: outbox.DomainEvent) -> None:
        seen.append(event.id)

    outbox.register_subscriber(name, [type_], late)
    try:
        report = await replay(database, type_=type_, since=since, subscriber=name)
        assert (report.delivered, report.failed) == (2, 0)
        assert seen == old
        again = await replay(database, type_=type_, since=since, subscriber=name)
        assert again.delivered == 0, "already handled: skipped"
        too_late = await replay(
            database, type_=type_, since=datetime.now(UTC) + timedelta(hours=1), subscriber=name
        )
        assert too_late.delivered == 0
        with pytest.raises(ReplayError, match="No subscriber called"):
            await replay(database, type_=type_, since=since, subscriber="nobody")
    finally:
        outbox.unregister_subscriber(name)


async def test_the_cli_lists_and_replays(
    database: Database,
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    from pathcreators.outbox import cli

    type_ = f"test.cli_{uuid.uuid4().hex[:8]}"
    name = type_.replace(".", "-")
    outbox_id = await _emit(database, type_)
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    get_settings.cache_clear()

    assert await cli.run(cli.build_parser().parse_args(["list", "--type", type_])) == 0
    [line] = capsys.readouterr().out.splitlines()
    listed = json.loads(line)
    assert (listed["id"], listed["type"], listed["state"]) == (str(outbox_id), type_, "waiting")
    assert listed["payload"] == {"n": 1, "at": "00000000-0000-0000-0000-000000000001"}

    assert await cli.run(cli.build_parser().parse_args(["dispatch"])) == 0
    capsys.readouterr()
    await cli.run(cli.build_parser().parse_args(["list", "--type", type_]))
    assert json.loads(capsys.readouterr().out)["state"] == "dispatched"

    async def late(db: AsyncSession, event: outbox.DomainEvent) -> None:
        return None

    outbox.register_subscriber(name, [type_], late)
    try:
        args = ["replay", "--type", type_, "--since", "2020-01-01", "--subscriber", name]
        assert await cli.run(cli.build_parser().parse_args(args)) == 0
        assert "Replayed 1 event(s)" in capsys.readouterr().out
        await cli.run(cli.build_parser().parse_args(["list", "--type", type_]))
        assert json.loads(capsys.readouterr().out)["delivered_to"] == [name]
    finally:
        outbox.unregister_subscriber(name)
