"""Close early / extend (EVT-03) and suspend / restore (GW-08) through the HTTP API, on a real
database: who may, what is stored, the audit log, the outbox event, and what the gateway's
lookups then answer (E06.S4.T2, T3).

The gateway with the real Claude Code CLI is ``test_event_window_demo.py``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators.db.session import Database
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.gateway.access.directory import DbBuilderDirectory, DbTeamDirectory
from pathcreators.gateway.window.source import DbEventWindows
from tests.db._auth_support import AuthHarness, auth_harness

MANAGER = "sam@example.org"
OUTSIDER = "olu@example.org"
ADMIN = "ada@example.org"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        yield harness


@pytest.fixture
async def app_sessions(app_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """The app's least-privilege role, as the gateway connects."""
    engine = create_async_engine(app_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _user(db: AsyncSession, name: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    await db.execute(
        text("INSERT INTO users (id, email, display_name) VALUES (:id, :email, :name)"),
        {"id": user_id, "email": f"{user_id.hex[:12]}@example.org", "name": name},
    )
    return user_id


async def _seed_open_event(
    db: AsyncSession, *, opened_ago: timedelta = timedelta(hours=2)
) -> dict[str, uuid.UUID]:
    """An event whose AI access opened ``opened_ago`` and closes in 3 hours; it ends in 4
    hours. One approved team: Lina (leader, builder) and Maya (builder)."""
    now = datetime.now(UTC).replace(microsecond=0)
    event_id, team_id = uuid.uuid4(), uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
            " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
            " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
            " 'Build Night Beirut', 'Asia/Beirut', :o, :e, :o, :o, :c, 10, 6, 1000, 100, 10, 50)"
        ),
        {
            "id": event_id,
            "o": now - opened_ago,
            "e": now + timedelta(hours=4),
            "c": now + timedelta(hours=3),
        },
    )
    lina, maya = await _user(db, "Lina"), await _user(db, "Maya")
    await db.execute(
        text(
            "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
            " VALUES (:t, :e, 'Lamplight', :l, 'approved')"
        ),
        {"t": team_id, "e": event_id, "l": lina},
    )
    for uid, role in ((lina, "leader"), (maya, "member")):
        await db.execute(
            text(
                "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
                " VALUES (:t, :e, :u, :r, true)"
            ),
            {"t": team_id, "e": event_id, "u": uid, "r": role},
        )
    await db.commit()
    return {"event": event_id, "team": team_id, "lina": lina, "maya": maya}


async def _as(auth: AuthHarness, email: str, role: Role | None, event: uuid.UUID | None) -> None:
    await auth.sign_in(email)
    if role is None:
        return
    database: Database = auth.app.state.database
    async with database.session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role, event_id=event)
        await db.commit()


async def _post(auth: AuthHarness, url: str, body: dict[str, Any] | None = None) -> Response:
    return await auth.client.post(url, json=body or {}, headers={"X-CSRF-Token": auth.csrf})


async def _scalar(owner: async_sessionmaker[AsyncSession], sql: str, **params: Any) -> Any:
    async with owner() as db:
        return (await db.execute(text(sql), params)).scalar()


async def _audit(owner: async_sessionmaker[AsyncSession], event_id: uuid.UUID) -> list[Any]:
    async with owner() as db:
        rows = await db.execute(
            text(
                "SELECT action, target_type, target_id, team_id, details FROM audit_events"
                " WHERE event_id = :e ORDER BY seq"
            ),
            {"e": event_id},
        )
        return list(rows.all())


async def _outbox(owner: async_sessionmaker[AsyncSession], event_id: uuid.UUID) -> list[Any]:
    async with owner() as db:
        rows = await db.execute(
            text("SELECT type, payload FROM outbox_events WHERE event_id = :e ORDER BY seq"),
            {"e": event_id},
        )
        return list(rows.all())


# --- close early / extend -------------------------------------------------------------------


async def test_close_early_then_extend_past_the_end(
    auth: AuthHarness,
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
    event = ids["event"]
    await _as(auth, MANAGER, Role.EVENT_MANAGER, event)
    windows = DbEventWindows(app_sessions, ttl_seconds=0)
    before = await windows.window(event)
    assert before is not None
    assert before.timezone == "Asia/Beirut"

    closed = await _post(auth, f"/api/events/{event}/window/close", {"reason": "Venue closing"})
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["status"] == "ended"
    assert body["window_closed_early_at"] == body["window_closes_at"]
    now = datetime.now(UTC)
    closes = datetime.fromisoformat(body["window_closes_at"])
    assert now - timedelta(seconds=5) <= closes <= now
    after = await windows.window(event)
    assert after is not None
    assert after.closes_at == closes

    again = await _post(auth, f"/api/events/{event}/window/close")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "window_already_closed"

    # Extending reopens it, and may run past the event's end (which stays put).
    ends_at = datetime.fromisoformat(body["ends_at"])
    target = (ends_at + timedelta(hours=2)).replace(microsecond=0)
    extended = await _post(
        auth, f"/api/events/{event}/window/extend", {"closes_at": target.isoformat()}
    )
    assert extended.status_code == 200, extended.text
    out = extended.json()
    assert out["status"] == "open"
    assert out["window_closed_early_at"] is None
    assert datetime.fromisoformat(out["window_closes_at"]) == target
    assert datetime.fromisoformat(out["ends_at"]) == ends_at
    assert datetime.fromisoformat(out["window_latest_close"]) == ends_at + timedelta(hours=24)

    # An ordinary edit afterwards still works (the moved close isn't re-checked) ...
    renamed = await auth.client.patch(
        f"/api/events/{event}", json={"name": "Build Night Beirut 2"},
        headers={"X-CSRF-Token": auth.csrf},
    )  # fmt: skip
    assert renamed.status_code == 200, renamed.text

    # ... and both changes are audited and reach the outbox as event.updated.
    audit = [(a, t, d) for a, t, _, _, d in await _audit(owner, event) if a.startswith("event.")]
    actions = [a for a, _, _ in audit]
    assert actions[:2] == ["event.window_closed_early", "event.window_extended"]
    assert audit[0][2]["reason"] == "Venue closing"
    assert audit[1][2]["changed"]["window_closes_at"]["to"] == target.isoformat()
    events = await _outbox(owner, event)
    window_events = [p for t, p in events if t == "event.updated" and "window" in p]
    assert [p["window"] for p in window_events] == ["closed_early", "extended"]
    assert all(p["changed"] == ["window_closes_at"] for p in window_events)


async def test_extend_rules(auth: AuthHarness, owner: async_sessionmaker[AsyncSession]) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
    event = ids["event"]
    await _as(auth, MANAGER, Role.EVENT_MANAGER, event)
    info = (await auth.client.get(f"/api/events/{event}")).json()
    closes = datetime.fromisoformat(info["window_closes_at"])
    latest = datetime.fromisoformat(info["window_latest_close"])

    for target, words in (
        (closes - timedelta(minutes=30), "later than when AI access closes now"),
        (datetime.now(UTC) - timedelta(minutes=1), "in the future"),
        (latest + timedelta(hours=1), "at most 24 hours after the event ends"),
    ):
        refused = await _post(
            auth, f"/api/events/{event}/window/extend", {"closes_at": target.isoformat()}
        )
        assert refused.status_code == 422, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == "invalid_window"
        assert words in detail["fields"]["closes_at"]
    exactly = await _post(
        auth, f"/api/events/{event}/window/extend", {"closes_at": latest.isoformat()}
    )
    assert exactly.status_code == 200, exactly.text

    # Ordinary edits still can't move the close past the end.
    upcoming = await auth.client.patch(
        f"/api/events/{event}",
        json={"window_closes_at": (latest - timedelta(minutes=5)).isoformat()},
        headers={"X-CSRF-Token": auth.csrf},
    )  # fmt: skip
    assert upcoming.status_code == 409  # times are locked once AI access opens


async def test_close_early_within_the_first_hour_and_reopen(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    """Closing ten minutes after opening breaks the "at least an hour" rule on purpose: the
    database allows it only for an early close."""
    async with owner() as db:
        ids = await _seed_open_event(db, opened_ago=timedelta(minutes=10))
    event = ids["event"]
    await _as(auth, ADMIN, Role.ADMIN, None)
    closed = await _post(auth, f"/api/events/{event}/window/close")
    assert closed.status_code == 200, closed.text
    # Reopening to a window shorter than an hour is refused in plain words.
    short = datetime.now(UTC) + timedelta(minutes=20)
    refused = await _post(
        auth, f"/api/events/{event}/window/extend", {"closes_at": short.isoformat()}
    )
    assert refused.status_code == 422
    assert "at least 1 hour" in refused.json()["detail"]["fields"]["closes_at"]
    later = datetime.now(UTC) + timedelta(hours=2)
    assert (
        await _post(auth, f"/api/events/{event}/window/extend", {"closes_at": later.isoformat()})
    ).status_code == 200

    # The constraint still holds for anything that isn't an early close.
    async with owner() as db:
        with pytest.raises(IntegrityError):
            await db.execute(
                text("UPDATE events SET window_closes_at = window_opens_at WHERE id = :e"),
                {"e": event},
            )


async def test_closing_an_event_that_has_not_opened_is_refused(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
        await db.execute(
            text(
                "UPDATE events SET starts_at = starts_at + interval '1 day', build_starts_at ="
                " build_starts_at + interval '1 day', window_opens_at = window_opens_at +"
                " interval '1 day', window_closes_at = window_closes_at + interval '1 day',"
                " ends_at = ends_at + interval '1 day' WHERE id = :e"
            ),
            {"e": ids["event"]},
        )
        await db.commit()
    await _as(auth, MANAGER, Role.EVENT_MANAGER, ids["event"])
    refused = await _post(auth, f"/api/events/{ids['event']}/window/close")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "window_not_open"


async def test_only_managers_of_the_event_and_admins(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
        other = await _seed_open_event(db)
    await _as(auth, OUTSIDER, Role.EVENT_MANAGER, other["event"])  # manages another event
    event, team = ids["event"], ids["team"]
    later = (datetime.now(UTC) + timedelta(hours=4)).isoformat()
    for url, body in (
        (f"/api/events/{event}/window/close", {}),
        (f"/api/events/{event}/window/extend", {"closes_at": later}),
        (f"/api/events/{event}/teams/{team}/suspend", {}),
        (f"/api/events/{event}/teams/{team}/restore", None),
        (f"/api/events/{event}/teams/{team}/members/{ids['maya']}/suspend", {}),
        (f"/api/events/{event}/teams/{team}/members/{ids['maya']}/restore", None),
    ):
        assert (await _post(auth, url, body)).status_code == 403, url
    assert (await auth.client.get(f"/api/events/{event}/access")).status_code == 403
    # A team of another event can't be reached through an event you manage.
    cross = await _post(auth, f"/api/events/{other['event']}/teams/{team}/suspend")
    assert cross.status_code == 404
    assert cross.json()["detail"]["code"] == "team_not_found"
    assert await _scalar(owner, "SELECT count(*) FROM access_suspensions") == 0


# --- suspend / restore ------------------------------------------------------------------------


async def test_suspend_and_restore_a_builder_and_a_team(
    auth: AuthHarness,
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
    event, team, maya, lina = ids["event"], ids["team"], ids["maya"], ids["lina"]
    await _as(auth, MANAGER, Role.EVENT_MANAGER, event)
    builders = DbBuilderDirectory(app_sessions, ttl_seconds=0)
    teams = DbTeamDirectory(app_sessions, ttl_seconds=0)

    base = f"/api/events/{event}/teams/{team}"
    hit = await _post(auth, f"{base}/members/{maya}/suspend", {"reason": "Shared their token"})
    assert hit.status_code == 200, hit.text
    out = hit.json()
    assert out["changed"] is True
    people = {m["display_name"]: m for m in out["access"]["teams"][0]["members"]}
    assert people["Maya"]["suspension"]["reason"] == "Shared their token"
    assert people["Maya"]["suspension"]["suspended_by_name"]
    assert people["Lina"]["suspension"] is None
    assert (await builders.builder_status(maya, team)).suspended
    assert not (await builders.builder_status(lina, team)).suspended
    team_status = await teams.team_status(team)
    assert team_status is not None
    assert not team_status.suspended

    twice = await _post(auth, f"{base}/members/{maya}/suspend")
    assert twice.json()["changed"] is False

    whole = await _post(auth, f"{base}/suspend")
    assert whole.json()["access"]["teams"][0]["suspension"] is not None
    team_status = await teams.team_status(team)
    assert team_status is not None
    assert team_status.suspended

    view = (await auth.client.get(f"/api/events/{event}/access")).json()
    assert [t["name"] for t in view["teams"]] == ["Lamplight"]
    assert view["teams"][0]["members"][0]["role"] == "leader"  # the leader first

    assert (await _post(auth, f"{base}/restore")).json()["changed"] is True
    assert (await _post(auth, f"{base}/members/{maya}/restore")).json()["changed"] is True
    assert (await _post(auth, f"{base}/restore")).json()["changed"] is False
    assert not (await builders.builder_status(maya, team)).suspended
    team_status = await teams.team_status(team)
    assert team_status is not None
    assert not team_status.suspended
    assert await _scalar(owner, "SELECT count(*) FROM access_suspensions") == 0

    audit = [row for row in await _audit(owner, event) if not row[0].startswith("role.")]
    assert [(a, t) for a, t, *_ in audit] == [
        ("builder.ai_suspended", "user"),
        ("team.ai_suspended", "team"),
        ("team.ai_restored", "team"),
        ("builder.ai_restored", "user"),
    ]
    assert audit[0][2] == str(maya)
    assert audit[0][3] == team
    # The reason stays on the suspension row only: the audit log says one was given.
    assert audit[0][4] == {"reason_given": True}
    assert audit[1][4] == {"reason_given": False}
    assert "Shared their token" not in str([row[4] for row in audit])
    events = [(t, p) for t, p in await _outbox(owner, event) if t.startswith("access.")]
    assert [t for t, _ in events] == [
        "access.suspended",
        "access.suspended",
        "access.restored",
        "access.restored",
    ]
    assert events[0][1]["user_id"] == str(maya)
    assert events[1][1]["user_id"] is None


async def test_leaving_and_rejoining_does_not_escape_a_builder_suspension(
    auth: AuthHarness,
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
        other_team = uuid.uuid4()
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:t, :e, 'Beacon', :l, 'approved')"
            ),
            {"t": other_team, "e": ids["event"], "l": ids["lina"]},
        )
        await db.commit()
    event, team, maya = ids["event"], ids["team"], ids["maya"]
    await _as(auth, MANAGER, Role.EVENT_MANAGER, event)
    builders = DbBuilderDirectory(app_sessions, ttl_seconds=0)
    base = f"/api/events/{event}/teams/{team}"
    assert (await _post(auth, f"{base}/members/{maya}/suspend")).status_code == 200

    async def move(to: uuid.UUID | None) -> None:
        async with owner() as db:
            await db.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": maya})
            if to is not None:
                await db.execute(
                    text(
                        "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
                        " VALUES (:t, :e, :u, 'member', true)"
                    ),
                    {"t": to, "e": event, "u": maya},
                )
            await db.commit()

    # She leaves: the suspension stays (shown as "not on a team now"), without its membership.
    await move(None)
    assert await _scalar(owner, "SELECT count(*) FROM access_suspensions") == 1
    assert await _scalar(owner, "SELECT membership_id FROM access_suspensions") is None
    view = (await auth.client.get(f"/api/events/{event}/access")).json()
    assert [(o["display_name"], o["team_id"]) for o in view["off_team"]] == [("Maya", str(team))]
    # She rejoins the same team, or joins another team of the event: still suspended.
    await move(team)
    assert (await builders.builder_status(maya, team)).suspended
    await move(other_team)
    assert (await builders.builder_status(maya, other_team)).suspended
    view = (await auth.client.get(f"/api/events/{event}/access")).json()
    assert view["off_team"] == []
    beacon = next(t for t in view["teams"] if t["name"] == "Beacon")
    assert beacon["members"][0]["suspension"] is not None
    # A manager can restore her through the team she was suspended on, wherever she is now.
    restored = await _post(auth, f"{base}/members/{maya}/restore")
    assert restored.json()["changed"] is True
    assert not (await builders.builder_status(maya, other_team)).suspended


async def test_suspension_needs_a_member_and_a_short_reason(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
    await _as(auth, MANAGER, Role.EVENT_MANAGER, ids["event"])
    base = f"/api/events/{ids['event']}/teams/{ids['team']}"
    stranger = uuid.uuid4()
    gone = await _post(auth, f"{base}/members/{stranger}/suspend")
    assert gone.status_code == 404
    assert gone.json()["detail"]["code"] == "member_not_found"
    too_long = await _post(auth, f"{base}/suspend", {"reason": "x" * 501})
    assert too_long.status_code == 422
    assert too_long.json()["detail"]["code"] == "reason_too_long"


async def test_suspension_reasons_in_export_erasure_and_retention(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    from pathcreators.gateway.access.personal_data import (
        delete_old_suspensions,
        erase_suspensions,
        export_suspensions,
    )
    from pathcreators.privacy import load_personal_data
    from pathcreators.privacy.registry import policies, sources

    load_personal_data()
    assert "ai_access_suspensions" in {s.name for s in sources.all()}
    assert "access.suspensions" in {p.name for p in policies.all()}
    async with owner() as db:
        ids = await _seed_open_event(db)
    await _as(auth, MANAGER, Role.EVENT_MANAGER, ids["event"])
    base = f"/api/events/{ids['event']}/teams/{ids['team']}"
    await _post(auth, f"{base}/members/{ids['maya']}/suspend", {"reason": "Shared their token"})
    await _post(auth, f"{base}/members/{ids['lina']}/suspend", {"reason": "Asked to pause"})
    await _post(auth, f"{base}/suspend")
    async with owner() as db:
        exported = await export_suspensions(db, ids["maya"])
        assert [(e["event"], e["reason"]) for e in exported] == [
            ("Build Night Beirut", "Shared their token")
        ]
        assert await erase_suspensions(db, ids["maya"]) == 1
        await db.commit()
        assert await export_suspensions(db, ids["maya"]) == []
        now = datetime.now(UTC)
        assert await delete_old_suspensions(db, now) == 0  # the event hasn't ended
        assert await delete_old_suspensions(db, now + timedelta(days=31)) == 2
        await db.commit()
    assert await _scalar(owner, "SELECT count(*) FROM access_suspensions") == 0


# --- after the window and its grace: "event closed", not "sign in again" -------------------


async def test_a_token_past_the_window_and_grace_says_event_closed(
    owner: async_sessionmaker[AsyncSession], app_sessions: async_sessionmaker[AsyncSession]
) -> None:
    import secrets

    from pathcreators.gateway.access.pipeline import (
        AccessContext,
        AccessDenied,
        Caller,
        DenialKind,
        ExpiredToken,
        TokenStep,
    )
    from pathcreators.security.device.lookup import BuilderTokenVerifier, find_live_token
    from pathcreators.security.device.tokens import new_builder_token, token_digest

    pepper = secrets.token_bytes(32)
    async with owner() as db:
        ids = await _seed_open_event(db, opened_ago=timedelta(hours=4))
        tokens = {}
        for name in ("live", "revoked"):
            tokens[name] = new_builder_token()
            await db.execute(
                text(
                    "INSERT INTO builder_tokens (token_hash, user_id, team_id, event_id,"
                    " client_name, expires_at, revoked_at, revoked_reason) VALUES (:h, :u, :t,"
                    " :e, 'creator', now() + interval '2 days', :r, :why)"
                ),
                {
                    "h": token_digest(pepper, tokens[name]),
                    "u": ids["maya"],
                    "t": ids["team"],
                    "e": ids["event"],
                    "r": datetime.now(UTC) if name == "revoked" else None,
                    "why": "admin" if name == "revoked" else None,
                },
            )
        # AI access closed early, 2 hours ago: past the 1-hour grace.
        await db.execute(
            text(
                "UPDATE events SET window_closes_at = now() - interval '2 hours',"
                " window_closed_early_at = now() - interval '2 hours' WHERE id = :e"
            ),
            {"e": ids["event"]},
        )
        await db.commit()

    verifier = BuilderTokenVerifier(app_sessions, pepper, grace=timedelta(hours=1))
    expired = await verifier.verify(tokens["live"])
    assert isinstance(expired, ExpiredToken)
    assert expired.event_name == "Build Night Beirut"
    assert expired.claims.builder_id == ids["maya"]
    assert await verifier.verify(tokens["revoked"]) is None
    assert await verifier.verify(new_builder_token()) is None
    async with app_sessions() as db:  # the Creator endpoints still treat it as not live
        live = await find_live_token(
            db, pepper, tokens["live"], now=datetime.now(UTC), grace=timedelta(hours=1)
        )
        assert live is None

    step = TokenStep(verifier)
    with pytest.raises(AccessDenied) as closed:
        await step.check(AccessContext(Caller(token=tokens["live"], now=datetime.now(UTC))))
    assert closed.value.code == "event_closed"
    assert closed.value.kind is DenialKind.POLICY  # 429, no retry
    for token in (tokens["revoked"], new_builder_token()):
        with pytest.raises(AccessDenied) as bad:
            await step.check(AccessContext(Caller(token=token, now=datetime.now(UTC))))
        assert (bad.value.code, bad.value.kind) == ("bad_token", DenialKind.AUTH)  # 401
