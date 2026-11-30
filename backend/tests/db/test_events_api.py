"""/api/events and the audit log, through the HTTP API on a real database (E04.S2).

The story demo is ``test_demo_oversized_team_limit_warns_and_is_audited``.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.domain.events.capacity import (
    UpstreamCapacity,
    reset_capacity_provider,
    set_capacity_provider,
)
from pathcreators.domain.events.service import get_event
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role, revoke_role
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._events_support import event_body, event_times, insert_event

CAPACITY_ENV = {
    "PATHCREATORS_CAPACITY_AI_TOKENS_PER_HOUR": "10000000",  # 55M over a 5.5 h window
    "PATHCREATORS_CAPACITY_AI_REQUESTS_PER_HOUR": "10000",
    "PATHCREATORS_CAPACITY_AI_CONCURRENT_BUILDERS": "100",
    "PATHCREATORS_CAPACITY_DESIGN_REQUESTS_PER_HOUR": "1000",
}


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    for key, value in CAPACITY_ENV.items():
        monkeypatch.setenv(key, value)
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        yield harness
    reset_capacity_provider()


async def _grant(
    auth: AuthHarness, email: str, role: Role, event: uuid.UUID | None = None
) -> uuid.UUID:
    database: Database = auth.app.state.database
    async with database.session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role, event_id=event)
        await db.commit()
        return user.id


async def _sign_in_as(
    auth: AuthHarness, email: str, role: Role | None = None, event: uuid.UUID | None = None
) -> None:
    await auth.sign_in(email)
    if role is not None:
        await _grant(auth, email, role, event)


async def _send(auth: AuthHarness, method: str, url: str, json: Any = None) -> Response:
    return await auth.client.request(method, url, json=json, headers={"X-CSRF-Token": auth.csrf})


async def _create(auth: AuthHarness, **overrides: Any) -> dict[str, Any]:
    response = await _send(auth, "POST", "/api/events", event_body(**overrides))
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


async def _audit(auth: AuthHarness, event_id: str) -> list[dict[str, Any]]:
    response = await auth.client.get(f"/api/events/{event_id}/audit")
    assert response.status_code == 200, response.text
    entries: list[dict[str, Any]] = response.json()["entries"]
    return entries


async def _open_window_now(auth: AuthHarness, event_id: str) -> None:
    database: Database = auth.app.state.database
    async with database.session() as db:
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


# --- the demo ----------------------------------------------------------------------------


async def test_demo_oversized_team_limit_warns_and_is_audited(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)

    event = await _create(auth)
    assert event["capacity"]["status"] == "ok"
    assert {c["status"] for c in event["capacity"]["checks"]} == {"ok"}

    response = await _send(auth, "PATCH", f"/api/events/{event['id']}", {"max_teams": 200})
    assert response.status_code == 200, response.text
    changed = response.json()
    assert changed["max_teams"] == 200
    capacity = changed["capacity"]
    assert capacity["status"] == "warning"  # a warning, and the save still went through
    over = {(c["service"], c["measure"]): c for c in capacity["checks"] if c["status"] == "over"}
    # Builders at once: 200 teams x 6 people against room for 100.
    assert over[("ai", "concurrent_builders")]["expected"] == 200 * 6
    assert over[("ai", "concurrent_builders")]["available"] == 100
    # Tokens per hour at peak: 200 teams x 2M tokens over 5.5 hours, x2 for the busiest hour.
    assert over[("ai", "tokens_per_hour")]["expected"] == math.ceil(200 * 2_000_000 / 5.5 * 2)
    assert over[("ai", "tokens_per_hour")]["available"] == 10_000_000
    assert over[("design", "requests_per_hour")]["expected"] == math.ceil(200 * 200 / 5.5 * 2)
    assert capacity["peak_factor"] == 2.0
    assert capacity["overlapping_events"] == 0

    # The event page shows the same warning.
    page = (await auth.client.get(f"/api/events/{event['id']}")).json()
    assert page["capacity"]["status"] == "warning"

    entries = await _audit(auth, event["id"])
    assert [e["action"] for e in entries] == ["event.updated", "event.created"]
    updated, created = entries
    assert updated["details"] == {"changed": {"max_teams": {"from": 10, "to": 200}}}
    assert updated["actor"]["type"] == "user"
    assert updated["actor"]["name"] == "Sam"
    assert updated["target_type"] == "event"
    assert updated["target_id"] == event["id"]
    assert created["details"]["fields"]["name"] == "Build Night Beirut"
    assert created["details"]["fields"]["default_quotas.ai_tokens"] == 2_000_000


# --- create and edit ---------------------------------------------------------------------


async def test_create_returns_every_field(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "root@example.org", Role.ADMIN)
    event = await _create(auth, name="  Build   Night\tBeirut ")
    assert event["name"] == "Build Night Beirut"
    assert event["status"] == "upcoming"
    assert event["locked_fields"] == []
    assert event["timezone"] == "Asia/Beirut"
    assert event["default_quotas"] == {
        "ai_tokens": 2_000_000,
        "ai_requests": 2_000,
        "design_requests": 200,
    }
    assert event["spend_cap_usd"] == 50
    assert event["max_team_size"] == 6
    times = event_times()
    assert datetime.fromisoformat(event["window_closes_at"]) > times["window_opens_at"]


async def test_edit_changes_only_what_was_sent(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    response = await _send(
        auth,
        "PATCH",
        f"/api/events/{event['id']}",
        {"name": "Build Night Amman", "default_quotas": {"design_requests": 0}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "Build Night Amman"
    assert body["default_quotas"] == {
        "ai_tokens": 2_000_000,
        "ai_requests": 2_000,
        "design_requests": 0,
    }
    # Design switched off for the event: no design check.
    assert all(c["service"] == "ai" for c in body["capacity"]["checks"])
    entries = await _audit(auth, event["id"])
    assert entries[0]["details"]["changed"] == {
        "name": {"from": "Build Night Beirut", "to": "Build Night Amman"},
        "default_quotas.design_requests": {"from": 200, "to": 0},
    }


async def test_the_slug_is_shown_unique_and_read_only(auth: AuthHarness) -> None:
    """E07.S4: the event in team web addresses; made by the platform, never set by people."""
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    first = await _create(auth, name="Build Night Beirut")
    second = await _create(auth, name="Build Night: Beirut")
    assert (first["slug"], second["slug"]) == ("build-night-beirut", "build-night-beirut-2")
    response = await _send(auth, "PATCH", f"/api/events/{first['id']}", {"slug": "mine"})
    assert response.status_code == 422
    renamed = await _send(auth, "PATCH", f"/api/events/{first['id']}", {"name": "Amman"})
    assert renamed.json()["slug"] == "amman"  # follows the name until anything is handed out


async def test_an_edit_that_changes_nothing_writes_nothing(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    response = await _send(auth, "PATCH", f"/api/events/{event['id']}", {"max_teams": 10})
    assert response.status_code == 200
    assert [e["action"] for e in await _audit(auth, event["id"])] == ["event.created"]


async def test_after_ai_access_opens_only_some_fields_can_change(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    url = f"/api/events/{event['id']}"
    await _open_window_now(auth, event["id"])
    page = (await auth.client.get(url)).json()
    assert page["status"] == "open"
    assert set(page["locked_fields"]) == {
        "timezone",
        "starts_at",
        "ends_at",
        "build_starts_at",
        "window_opens_at",
        "window_closes_at",
        "default_quotas.ai_tokens",
        "default_quotas.ai_requests",
        "default_quotas.design_requests",
        "miro_mode",
    }

    # Name and team limits still change, although AI access opened in the past: "opens in the
    # future" is checked only when the opening time itself changes. The spend cap still changes
    # too, but a manager may only lower it now (E14.S6 R-20, test_spend).
    allowed = {"name": "Renamed", "max_teams": 12, "max_team_size": 5}
    response = await _send(auth, "PATCH", url, allowed)
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Renamed"

    for change in (
        {"default_quotas": {"ai_tokens": 5}},
        {"window_closes_at": event["ends_at"]},
        {"timezone": "UTC"},
        {"max_teams": 13, "starts_at": event["build_starts_at"]},
    ):
        locked = await _send(auth, "PATCH", url, change)
        assert locked.status_code == 409, change
        detail = locked.json()["detail"]
        assert detail["code"] == "event_locked"
        assert set(detail["fields"]) <= set(page["locked_fields"])
    assert (await auth.client.get(url)).json()["max_teams"] == 12  # the mixed change did nothing


# --- validation --------------------------------------------------------------------------


async def test_dates_and_window_are_checked_with_clear_errors(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    t = event_times()
    body = event_body(
        ends_at=(t["starts_at"] - timedelta(hours=1)).isoformat(),
        window_closes_at=(t["window_opens_at"] - timedelta(minutes=5)).isoformat(),
        max_teams=0,
        name=" ",
    )
    response = await _send(auth, "POST", "/api/events", body)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_event"
    assert set(detail["fields"]) == {
        "name",
        "ends_at",
        "build_starts_at",
        "window_closes_at",
        "max_teams",
    }
    assert detail["fields"]["ends_at"] == "The event has to end after it starts."
    assert detail["fields"]["window_closes_at"] == "AI access has to close after it opens."
    assert detail["message"] == "5 fields need attention."


async def test_edit_is_checked_against_the_whole_event(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    late = datetime.fromisoformat(event["ends_at"]) + timedelta(hours=1)
    response = await _send(
        auth, "PATCH", f"/api/events/{event['id']}", {"window_closes_at": late.isoformat()}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["fields"] == {
        "window_closes_at": "AI access has to close by the time the event ends."
    }
    assert [e["action"] for e in await _audit(auth, event["id"])] == ["event.created"]


async def test_times_need_a_time_zone(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    body = event_body(starts_at="2030-01-01T18:00:00")
    assert (await _send(auth, "POST", "/api/events", body)).status_code == 422


async def test_ai_access_must_open_in_the_future(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    past = datetime.now(UTC) - timedelta(hours=1)
    body = event_body(
        starts_at=past.isoformat(),
        window_opens_at=past.isoformat(),
        build_starts_at=(past + timedelta(minutes=30)).isoformat(),
        window_closes_at=(past + timedelta(hours=5)).isoformat(),
        ends_at=(past + timedelta(hours=6)).isoformat(),
    )
    response = await _send(auth, "POST", "/api/events", body)
    assert response.status_code == 422
    assert response.json()["detail"]["fields"] == {
        "window_opens_at": "AI access has to open in the future."
    }


# --- who may do what ---------------------------------------------------------------------


async def test_signed_out_people_get_401(auth: AuthHarness) -> None:
    await auth.refresh_csrf()
    assert (await auth.client.get("/api/events")).status_code == 401
    assert (await _send(auth, "POST", "/api/events", event_body())).status_code == 401


async def test_participants_cannot_create_or_read_events(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    await _sign_in_as(auth, "maya@example.org")
    assert (await auth.client.get("/api/events")).json() == []
    response = await _send(auth, "POST", "/api/events", event_body())
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "forbidden"
    assert (await auth.client.get(f"/api/events/{event['id']}")).status_code == 403
    patch = await _send(auth, "PATCH", f"/api/events/{event['id']}", {"max_teams": 2})
    assert patch.status_code == 403
    assert (await auth.client.get(f"/api/events/{event['id']}/audit")).status_code == 403


async def test_a_manager_of_one_event_edits_only_that_event(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "root@example.org", Role.ADMIN)
    mine = await _create(auth, name="Mine")
    other = await _create(auth, name="Other")

    await _sign_in_as(auth, "lea@example.org", Role.EVENT_MANAGER, uuid.UUID(mine["id"]))
    listed = (await auth.client.get("/api/events")).json()
    assert [e["name"] for e in listed] == ["Mine"]
    ok = await _send(auth, "PATCH", f"/api/events/{mine['id']}", {"max_teams": 12})
    assert ok.status_code == 200
    assert (
        await _send(auth, "PATCH", f"/api/events/{other['id']}", {"max_teams": 12})
    ).status_code == 403
    assert (await auth.client.get(f"/api/events/{other['id']}")).status_code == 403
    # Only admins and platform-wide managers create events.
    assert (await _send(auth, "POST", "/api/events", event_body())).status_code == 403
    assert (await auth.client.get("/api/audit")).status_code == 403


async def test_a_platform_manager_sees_and_edits_every_event(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "root@example.org", Role.ADMIN)
    first = await _create(auth, name="First")
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    second = await _create(auth, name="Second")
    names = {e["name"] for e in (await auth.client.get("/api/events")).json()}
    assert {"First", "Second"} <= names
    response = await _send(auth, "PATCH", f"/api/events/{first['id']}", {"max_team_size": 4})
    assert response.status_code == 200
    assert second["locked_fields"] == []


async def test_unknown_events_are_404(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    missing = uuid.uuid4()
    assert (await auth.client.get(f"/api/events/{missing}")).status_code == 404
    assert (
        await _send(auth, "PATCH", f"/api/events/{missing}", {"max_teams": 2})
    ).status_code == 404
    assert (await auth.client.get("/api/events/not-a-uuid")).status_code == 404


async def test_csrf_is_checked_on_create_and_edit(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    response = await auth.client.post("/api/events", json=event_body())
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "csrf_failed"


# --- capacity ----------------------------------------------------------------------------


async def test_capacity_is_unknown_when_not_configured(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in CAPACITY_ENV:
        monkeypatch.delenv(key)
    get_settings.cache_clear()
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    assert event["capacity"]["status"] == "unknown"
    assert {c["available"] for c in event["capacity"]["checks"]} == {None}


async def test_a_plugged_in_capacity_provider_is_used(auth: AuthHarness) -> None:
    class Pool:
        async def upstream_capacity(self, db: object) -> UpstreamCapacity:
            return UpstreamCapacity(ai_concurrent_builders=5, source="upstream pool")

    set_capacity_provider(Pool())
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    event = await _create(auth)
    capacity = event["capacity"]
    assert capacity["source"] == "upstream pool"
    assert capacity["status"] == "warning"  # 60 builders, room for 5


# --- the audit log -----------------------------------------------------------------------


async def test_role_grants_are_audited_without_emails(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "root@example.org", Role.ADMIN)
    event = await _create(auth)
    await auth.sign_in("lea@example.org")
    lea = await _grant(auth, "lea@example.org", Role.EVENT_MANAGER, uuid.UUID(event["id"]))
    database: Database = auth.app.state.database
    async with database.session() as db:
        assert await revoke_role(db, lea, Role.EVENT_MANAGER, event_id=uuid.UUID(event["id"]))
        await db.commit()

    await _sign_in_as(auth, "root@example.org")
    entries = await _audit(auth, event["id"])
    assert [e["action"] for e in entries] == ["role.revoked", "role.granted", "event.created"]
    granted = entries[1]
    assert granted["actor"] == {"type": "system", "user_id": None, "name": "admin-command"}
    assert granted["target_type"] == "user"
    assert granted["target_id"] == str(lea)
    assert granted["details"] == {"role": "event-manager", "scope": "event"}
    page = (await auth.client.get("/api/audit", params={"action": "role.granted"})).text
    assert "@" not in page


async def test_admins_read_and_filter_the_whole_log(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "root@example.org", Role.ADMIN)
    first = await _create(auth, name="First")
    second = await _create(auth, name="Second")

    only_first = (await auth.client.get("/api/audit", params={"event_id": first["id"]})).json()
    assert {e["event_id"] for e in only_first["entries"]} == {first["id"]}

    page = (await auth.client.get("/api/audit", params={"limit": 1})).json()
    assert len(page["entries"]) == 1
    assert page["entries"][0]["event_id"] == second["id"]
    older = (
        await auth.client.get("/api/audit", params={"limit": 1, "before": page["next_before"]})
    ).json()
    assert older["entries"][0]["seq"] < page["entries"][0]["seq"]

    assert (await auth.client.get("/api/audit", params={"team_id": str(uuid.uuid4())})).json() == {
        "entries": [],
        "next_before": None,
    }


async def test_event_managers_cannot_read_the_whole_log(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    assert (await auth.client.get("/api/audit")).status_code == 403


async def test_the_audit_log_is_append_only(migrated_database_url: str) -> None:
    engine = create_async_engine(migrated_database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO audit_events (actor_type, actor_name, action, target_type)"
                    " VALUES ('system', 'test', 'test.done', 'test')"
                )
            )
        for sql in (
            "UPDATE audit_events SET action = 'test.changed'",
            "DELETE FROM audit_events",
            "TRUNCATE audit_events",
        ):
            with pytest.raises(DBAPIError, match="append-only"):
                async with engine.begin() as conn:
                    await conn.execute(text(sql))
    finally:
        await engine.dispose()


async def test_deleting_an_event_removes_its_manager_grants(auth: AuthHarness) -> None:
    await auth.sign_in("lea@example.org")
    database: Database = auth.app.state.database
    async with database.session() as db:
        event_id = await insert_event(db)
        await db.commit()
    await _grant(auth, "lea@example.org", Role.EVENT_MANAGER, event_id)
    async with database.session() as db:
        await db.execute(text("DELETE FROM events WHERE id = :id"), {"id": event_id})
        await db.commit()
        left = await db.execute(
            text("SELECT count(*) FROM role_grants WHERE event_id = :id"), {"id": event_id}
        )
        assert left.scalar() == 0
        audited = await db.execute(
            text(
                "SELECT actor_name, action, details FROM audit_events"
                " WHERE event_id = :id AND actor_name = 'event-delete'"
            ),
            {"id": event_id},
        )
        rows = audited.all()
    assert len(rows) == 1
    assert rows[0].action == "role.revoked"
    assert rows[0].details == {"role": "event-manager", "scope": "event", "reason": "event_deleted"}


# --- review fixes: zero capacity, concurrency, overlap, time zones -------------------------


async def test_a_provider_with_zero_capacity_warns_instead_of_crashing(auth: AuthHarness) -> None:
    class Empty:
        async def upstream_capacity(self, db: object) -> UpstreamCapacity:
            return UpstreamCapacity(0, 0, 0, 0, source="upstream pool")

    set_capacity_provider(Empty())
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    await _create(auth)
    listed = await auth.client.get("/api/events")
    assert listed.status_code == 200
    capacity = listed.json()[0]["capacity"]
    assert capacity["status"] == "warning"
    assert {c["status"] for c in capacity["checks"]} == {"no_capacity"}
    assert {c["percent"] for c in capacity["checks"]} == {None}


async def test_ai_access_must_last_an_hour(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    t = event_times()
    body = event_body(window_closes_at=(t["build_starts_at"] + timedelta(minutes=10)).isoformat())
    response = await _send(auth, "POST", "/api/events", body)
    assert response.status_code == 422
    assert response.json()["detail"]["fields"] == {
        "window_closes_at": "AI access has to stay open for at least 1 hour."
    }


async def test_the_database_refuses_times_out_of_order(auth: AuthHarness) -> None:
    database: Database = auth.app.state.database
    async with database.session() as db:
        event_id = await insert_event(db)
        await db.commit()
    for sql in (
        "UPDATE events SET window_opens_at = build_starts_at + interval '1 minute' WHERE id = :id",
        "UPDATE events SET window_closes_at = window_opens_at + interval '30 minutes'"
        " WHERE id = :id",
        "UPDATE events SET build_starts_at = ends_at WHERE id = :id",
        "UPDATE events SET window_closes_at = build_starts_at WHERE id = :id",
    ):
        async with database.session() as db:
            with pytest.raises(IntegrityError, match="violates check constraint"):
                await db.execute(text(sql), {"id": event_id})


async def test_an_edit_locks_the_event_row(auth: AuthHarness) -> None:
    database: Database = auth.app.state.database
    async with database.session() as db:
        event_id = await insert_event(db)
        await db.commit()
    async with database.session() as first, database.session() as second:
        assert await get_event(first, event_id, for_update=True) is not None
        await second.execute(text("SET LOCAL lock_timeout = '200ms'"))
        with pytest.raises(DBAPIError, match="lock timeout"):
            await get_event(second, event_id, for_update=True)
        await second.rollback()
        await first.rollback()
    # Once the first edit is done, the next one goes through.
    async with database.session() as db:
        assert await get_event(db, event_id, for_update=True) is not None


async def test_overlapping_events_add_up(auth: AuthHarness) -> None:
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    first = await _create(auth, name="First", max_teams=10)
    second = await _create(auth, name="Second", max_teams=10)
    alone = await _create(
        auth,
        name="Later",
        **{k: v.isoformat() for k, v in event_times(start_in=timedelta(days=60)).items()},
    )
    page = (await auth.client.get(f"/api/events/{second['id']}")).json()
    assert page["capacity"]["overlapping_events"] == 1
    builders = {c["measure"]: c for c in page["capacity"]["checks"]}["concurrent_builders"]
    assert builders["expected"] == 2 * 10 * 6
    assert first["capacity"]["overlapping_events"] == 0  # computed before Second existed
    assert alone["capacity"]["overlapping_events"] == 0


async def test_events_have_a_time_zone(auth: AuthHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_EVENTS_DEFAULT_TIMEZONE", "Asia/Amman")
    get_settings.cache_clear()
    await _sign_in_as(auth, "sam@example.org", Role.EVENT_MANAGER)
    assert (await auth.client.get("/api/events/defaults")).json() == {
        "timezone": "Asia/Amman",
        "miro_frame_mode_allowed": False,
    }

    body = event_body()
    del body["timezone"]
    created = await _send(auth, "POST", "/api/events", body)
    assert created.json()["timezone"] == "Asia/Amman"

    bad = await _send(auth, "POST", "/api/events", event_body(timezone="Mars/Olympus"))
    assert bad.status_code == 422
    assert bad.json()["detail"]["fields"] == {
        "timezone": "Pick the event's time zone from the list, like Asia/Beirut."
    }
    moved = await _send(
        auth, "PATCH", f"/api/events/{created.json()['id']}", {"timezone": "Asia/Beirut"}
    )
    assert moved.json()["timezone"] == "Asia/Beirut"
