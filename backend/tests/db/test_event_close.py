"""E13.S1 on a real database, as the least-privilege app role: the close job (record, revoke,
audit, outbox, idempotent), what the gateways' access pipeline answers afterwards (AI and a
design route alike), and the close reminders (never twice, audited).

The scripted demo with the real Claude Code CLI and Mailpit is ``test_event_close_demo.py``.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.event_close.personal_data import delete_old_reminders, export_reminders
from pathcreators.event_close.reminders import ReminderDeliveryError, send_due_reminders
from pathcreators.event_close.settings import EventCloseSettings
from pathcreators.gateway.access.directory import DbBuilderDirectory, DbTeamDirectory
from pathcreators.gateway.access.pipeline import (
    AccessDenied,
    AccessPipeline,
    Caller,
    DenialKind,
    standard_pipeline,
)
from pathcreators.gateway.window.close import CloseReport, close_due_events, close_event
from pathcreators.gateway.window.source import DbEventWindows
from pathcreators.integrations.email import (
    EmailDeliveryError,
    EmailMessage,
    EmailService,
    InMemoryTransport,
)
from pathcreators.security.device.lookup import BuilderTokenVerifier
from pathcreators.security.device.tokens import new_builder_token, token_digest
from pathcreators.settings import get_settings

LOOKBACK = timedelta(hours=72)
GRACE = timedelta(hours=1)  # builder_token_grace_seconds' default
SETTINGS = EventCloseSettings()
BASE = "https://pathcreators.example"


@pytest.fixture
def pepper(monkeypatch: pytest.MonkeyPatch) -> Iterator[bytes]:
    value = secrets.token_urlsafe(32)
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", value)
    get_settings.cache_clear()
    yield value.encode()
    get_settings.cache_clear()


@pytest.fixture
def dispatches() -> Iterator[list[int]]:
    """Record outbox dispatch requests instead of draining the shared test database."""
    asked: list[int] = []

    async def trigger(database: Database) -> None:
        asked.append(1)

    outbox.set_dispatch_trigger(trigger)
    yield asked
    outbox.set_dispatch_trigger(None)


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def database(app_database_url: str) -> AsyncIterator[Database]:
    found = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert found is not None
    yield found
    await found.dispose()


async def _q(owner: async_sessionmaker[AsyncSession], sql: str, **params: Any) -> list[Any]:
    async with owner() as db:
        return list((await db.execute(text(sql), params)).all())


async def _exec(owner: async_sessionmaker[AsyncSession], sql: str, **params: Any) -> None:
    async with owner() as db:
        await db.execute(text(sql), params)
        await db.commit()


async def _user(db: AsyncSession, name: str, *, disabled: bool = False) -> uuid.UUID:
    user_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO users (id, email, display_name, disabled_at)"
            " VALUES (:id, :email, :name, :d)"
        ),
        {
            "id": user_id,
            "email": f"{name.lower()}-{user_id.hex[:8]}@example.org",
            "name": name,
            "d": datetime.now(UTC) if disabled else None,
        },
    )
    return user_id


async def seed(owner: async_sessionmaker[AsyncSession], *, closes_in: timedelta) -> dict[str, Any]:
    """Build Night Beirut: AI access opened 3 hours ago and closes in ``closes_in``. Team
    Lamplight (approved): Lina (leader) and Maya (builders), and Dov, whose account is
    disabled. Team Pending (pending): Pat."""
    now = datetime.now(UTC).replace(microsecond=0)
    event_id, team_id, pending_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with owner() as db:
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Beirut', 'Asia/Beirut', :o, :e, :o, :o, :c, 10, 6, 1000, 100,"
                " 10, 50)"
            ),
            {
                "id": event_id,
                "o": now - timedelta(hours=3),
                "e": now + max(closes_in, timedelta(0)) + timedelta(hours=1),
                "c": now + closes_in,
            },
        )
        lina, maya = await _user(db, "Lina"), await _user(db, "Maya")
        dov, pat = await _user(db, "Dov", disabled=True), await _user(db, "Pat")
        for tid, name, lead, status in (
            (team_id, "Lamplight", lina, "approved"),
            (pending_id, "Pending", pat, "pending"),
        ):
            await db.execute(
                text(
                    "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                    " VALUES (:t, :e, :n, :l, :s)"
                ),
                {"t": tid, "e": event_id, "n": name, "l": lead, "s": status},
            )
        for tid, uid, role in (
            (team_id, lina, "leader"),
            (team_id, maya, "member"),
            (team_id, dov, "member"),
            (pending_id, pat, "leader"),
        ):
            await db.execute(
                text(
                    "INSERT INTO memberships (team_id, event_id, user_id, role, is_builder)"
                    " VALUES (:t, :e, :u, :r, true)"
                ),
                {"t": tid, "e": event_id, "u": uid, "r": role},
            )
        await db.commit()
    return {"event": event_id, "team": team_id, "lina": lina, "maya": maya, "pat": pat}


async def add_token(
    owner: async_sessionmaker[AsyncSession],
    pepper: bytes,
    ids: dict[str, Any],
    who: str,
    *,
    revoked: str | None = None,
) -> str:
    token = new_builder_token()
    await _exec(
        owner,
        "INSERT INTO builder_tokens (token_hash, user_id, team_id, event_id, client_name,"
        " expires_at, revoked_at, revoked_reason) VALUES (:h, :u, :t, :e, 'creator',"
        " now() + interval '2 days', :r, :why)",
        h=token_digest(pepper, token),
        u=ids[who],
        t=ids["team"],
        e=ids["event"],
        r=datetime.now(UTC) if revoked else None,
        why=revoked,
    )
    return token


async def close_now(
    owner: async_sessionmaker[AsyncSession],
    event_id: uuid.UUID,
    ago: timedelta = timedelta(seconds=5),
) -> datetime:
    """A manager closed AI access early, ``ago`` (E06.S4's columns)."""
    closed = datetime.now(UTC).replace(microsecond=0) - ago
    await _exec(
        owner,
        "UPDATE events SET window_closes_at = :c, window_closed_early_at = :c WHERE id = :e",
        c=closed,
        e=event_id,
    )
    return closed


async def run_close(
    database: Database, event_id: uuid.UUID | None, now: datetime | None = None
) -> CloseReport:
    return await close_due_events(
        database, now=now or datetime.now(UTC), grace=GRACE, lookback=LOOKBACK, event_id=event_id
    )


def gateway_pipeline(sessions: async_sessionmaker[AsyncSession], pepper: bytes) -> AccessPipeline:
    """What the gateway builds (``gateway/app.py``'s ``default_pipeline``), caches off."""
    return standard_pipeline(
        tokens=BuilderTokenVerifier(sessions, pepper, ttl_seconds=0),
        builders=DbBuilderDirectory(sessions, ttl_seconds=0),
        teams=DbTeamDirectory(sessions, ttl_seconds=0),
        windows=DbEventWindows(sessions, ttl_seconds=0),
    )


async def refusal(pipeline: AccessPipeline, token: str, route: str = "/v1/messages") -> Any:
    with pytest.raises(AccessDenied) as denied:
        await pipeline.authorize(Caller(token=token, now=datetime.now(UTC), route=route))
    return denied.value


@pytest.fixture
async def app_sessions(app_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(app_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


# --- the close job ------------------------------------------------------------------------------


async def test_the_close_job_records_the_close_and_revokes_every_token_once(
    owner: async_sessionmaker[AsyncSession],
    database: Database,
    pepper: bytes,
    dispatches: list[int],
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=2))
    await add_token(owner, pepper, ids, "maya")
    await add_token(owner, pepper, ids, "maya")
    await add_token(owner, pepper, ids, "lina")
    await add_token(owner, pepper, ids, "lina", revoked="signed_out")
    other = await seed(owner, closes_in=timedelta(hours=2))  # still open: untouched
    await add_token(owner, pepper, other, "maya")

    # Open, then closed but within the grace period: nothing to do yet.
    assert (await run_close(database, ids["event"])).closed == []
    await close_now(owner, ids["event"])
    assert (await run_close(database, ids["event"])).closed == []

    closed_at = await close_now(owner, ids["event"], ago=GRACE + timedelta(minutes=1))
    report = await run_close(database, ids["event"])
    assert [(c.first_time, c.tokens_revoked) for c in report.closed] == [(True, 3)]
    assert dispatches == [1]

    closures = await _q(
        owner,
        "SELECT id, window_closes_at, early, tokens_revoked FROM access_closures"
        " WHERE event_id = :e",
        e=ids["event"],
    )
    assert [(c[1], c[2], c[3]) for c in closures] == [(closed_at, True, 3)]
    tokens = await _q(
        owner,
        "SELECT t.revoked_reason, c.closure_id IS NOT NULL FROM builder_tokens t LEFT JOIN"
        " closed_builder_tokens c ON c.token_id = t.id WHERE t.event_id = :e"
        " ORDER BY t.revoked_reason",
        e=ids["event"],
    )
    assert sorted(tuple(t) for t in tokens) == [
        ("event_closed", True),
        ("event_closed", True),
        ("event_closed", True),
        ("signed_out", False),  # revoked before the close: not the close's
    ]
    assert await _q(
        owner,
        "SELECT count(*) FROM builder_tokens WHERE event_id = :e AND revoked_at IS NULL",
        e=other["event"],
    ) == [(1,)]

    audit = await _q(
        owner,
        "SELECT action, actor_type, actor_name, details FROM audit_events WHERE event_id = :e"
        " ORDER BY seq",
        e=ids["event"],
    )
    assert [(a[0], a[2]) for a in audit] == [
        ("builder_token.revoked", "event-close"),
        ("event.access_closed", "event-close"),
    ]
    assert audit[0][3] == {"reason": "event_closed", "count": 3}
    assert audit[1][3]["early"] is True
    assert audit[1][3]["tokens_revoked"] == 3
    events = await _q(
        owner,
        "SELECT type, payload FROM outbox_events WHERE event_id = :e ORDER BY seq",
        e=ids["event"],
    )
    assert [e[0] for e in events] == ["event.access_closed"]
    assert events[0][1]["event_id"] == str(ids["event"])
    assert events[0][1]["closure_id"] == str(closures[0][0])

    # Re-running changes nothing: not even due any more.
    assert (await run_close(database, ids["event"])).closed == []
    assert (
        len(await _q(owner, "SELECT 1 FROM audit_events WHERE event_id = :e", e=ids["event"])) == 2
    )

    # A token that appears after the cut-off (none should) is revoked by the next run, under the
    # same close, with no second "access closed".
    await add_token(owner, pepper, ids, "maya")
    report = await run_close(database, ids["event"])
    assert [(c.first_time, c.tokens_revoked) for c in report.closed] == [(False, 1)]
    assert await _q(
        owner, "SELECT tokens_revoked FROM access_closures WHERE event_id = :e", e=ids["event"]
    ) == [(4,)]
    assert (
        len(await _q(owner, "SELECT 1 FROM outbox_events WHERE event_id = :e", e=ids["event"])) == 1
    )
    assert dispatches == [1]


async def test_a_window_reopened_before_the_job_runs_is_left_alone(
    owner: async_sessionmaker[AsyncSession], database: Database, pepper: bytes
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=1))
    await add_token(owner, pepper, ids, "maya")
    async with database.session() as db:
        assert await close_event(db, ids["event"], now=datetime.now(UTC), grace=GRACE) is None
        await db.commit()
    assert (
        await _q(owner, "SELECT 1 FROM access_closures WHERE event_id = :e", e=ids["event"]) == []
    )


async def test_old_closes_outside_the_lookback_are_skipped(
    owner: async_sessionmaker[AsyncSession], database: Database, dispatches: list[int]
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=1))
    report = await run_close(database, ids["event"], datetime.now(UTC) + LOOKBACK + GRACE)
    assert report.closed == []


async def test_close_early_then_extend_within_the_grace_keeps_the_same_token(
    owner: async_sessionmaker[AsyncSession],
    database: Database,
    app_sessions: async_sessionmaker[AsyncSession],
    pepper: bytes,
    dispatches: list[int],
) -> None:
    """The manager's decision: an early close followed by an extension within the grace period
    signs nobody out. The gateway refuses while it is closed, and the same token works again."""
    ids = await seed(owner, closes_in=timedelta(hours=2))
    maya = await add_token(owner, pepper, ids, "maya")
    pipeline = gateway_pipeline(app_sessions, pepper)

    await close_now(owner, ids["event"], ago=timedelta(minutes=50))
    denied = await refusal(pipeline, maya)
    assert denied.code == "event_closed"  # refused from the close second
    assert (await run_close(database, ids["event"])).closed == []  # the worker runs: no cut-off

    await _exec(
        owner,
        "UPDATE events SET window_closes_at = now() + interval '1 hour',"
        " window_closed_early_at = NULL WHERE id = :e",
        e=ids["event"],
    )
    assert (await pipeline.authorize(Caller(token=maya, now=datetime.now(UTC)))).builder_id
    assert await _q(
        owner, "SELECT revoked_at FROM builder_tokens WHERE event_id = :e", e=ids["event"]
    ) == [(None,)]
    assert (
        await _q(owner, "SELECT 1 FROM access_closures WHERE event_id = :e", e=ids["event"]) == []
    )
    assert dispatches == []


async def test_one_sweep_closes_every_due_event(
    owner: async_sessionmaker[AsyncSession],
    database: Database,
    pepper: bytes,
    dispatches: list[int],
) -> None:
    due = [await seed(owner, closes_in=timedelta(hours=2)) for _ in range(2)]
    recent = await seed(owner, closes_in=timedelta(hours=2))
    for ids in due:
        await add_token(owner, pepper, ids, "maya")
        await close_now(owner, ids["event"], ago=timedelta(hours=2))
    await add_token(owner, pepper, recent, "maya")
    await close_now(owner, recent["event"])  # within the grace: not yet

    report = await run_close(database, None)
    closed = {c.event_id: c.tokens_revoked for c in report.closed}
    assert {ids["event"] for ids in due} <= closed.keys()
    assert all(closed[ids["event"]] == 1 for ids in due)
    assert recent["event"] not in closed
    assert dispatches == [1]  # one dispatch request for the whole sweep
    again = await run_close(database, None)
    assert not {ids["event"] for ids in due} & {c.event_id for c in again.closed}


async def test_no_new_sign_ins_once_the_window_has_closed(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    from pathcreators.security.device.service import builder_options

    ids = await seed(owner, closes_in=timedelta(hours=2))
    async with database.session() as db:
        choices, _ = await builder_options(db, ids["maya"], now=datetime.now(UTC), grace=GRACE)
        assert [c.team_id for c in choices] == [ids["team"]]
    await close_now(owner, ids["event"])  # a moment ago: well within the grace
    async with database.session() as db:
        choices, blocked = await builder_options(
            db, ids["maya"], now=datetime.now(UTC), grace=GRACE
        )
    assert choices == []
    assert [(b.team_id, b.reason) for b in blocked] == [(ids["team"], "event_over")]


# --- what the gateways answer -------------------------------------------------------------------


async def test_after_the_close_every_gateway_says_event_closed_then_sign_in_again(
    owner: async_sessionmaker[AsyncSession],
    database: Database,
    app_sessions: async_sessionmaker[AsyncSession],
    pepper: bytes,
    dispatches: list[int],
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=2))
    maya = await add_token(owner, pepper, ids, "maya")
    gone = await add_token(owner, pepper, ids, "lina", revoked="signed_out")
    pipeline = gateway_pipeline(app_sessions, pepper)
    grant = await pipeline.authorize(Caller(token=maya, now=datetime.now(UTC)))
    assert grant.builder_id == ids["maya"]

    await close_now(owner, ids["event"], ago=GRACE + timedelta(minutes=1))
    await run_close(database, ids["event"])

    # Revoked, yet "event closed" (429, no retry), on the AI route and on a design route: any
    # gateway built on the shared pipeline (E10's design gateway too) refuses the same way.
    for route in ("/v1/messages", "/v1/messages/count_tokens", "/design/mcp"):
        denied = await refusal(pipeline, maya, route)
        assert (denied.code, denied.kind) == ("event_closed", DenialKind.POLICY), route
        assert "event closed. The build window for Build Night Beirut" in denied.message
    # A token signed out before the close is still just a bad token (401).
    denied = await refusal(pipeline, gone)
    assert (denied.code, denied.kind) == ("bad_token", DenialKind.AUTH)

    # The manager extends AI access: revoked tokens stay dead, and the builder is told to
    # sign in again. A new sign-in works.
    await _exec(
        owner,
        "UPDATE events SET window_closes_at = now() + interval '1 hour',"
        " window_closed_early_at = NULL WHERE id = :e",
        e=ids["event"],
    )
    denied = await refusal(pipeline, maya)
    assert (denied.code, denied.kind) == ("signed_out_at_close", DenialKind.POLICY)
    assert "run `creator login` to sign in again" in denied.message
    fresh = await add_token(owner, pepper, ids, "maya")
    assert (await pipeline.authorize(Caller(token=fresh, now=datetime.now(UTC)))).builder_id

    # A disabled account's token is never explained.
    await _exec(owner, "UPDATE users SET disabled_at = now() WHERE id = :u", u=ids["maya"])
    denied = await refusal(pipeline, maya)
    assert denied.code == "bad_token"


# --- the reminders ------------------------------------------------------------------------------


async def remind(
    database: Database, ids: dict[str, Any], mail: InMemoryTransport, now: datetime
) -> int:
    report = await send_due_reminders(
        database,
        email=EmailService(mail),
        settings=SETTINGS,
        public_base_url=BASE,
        now=now,
        event_id=ids["event"],
    )
    return report.sent


async def closes_at(owner: async_sessionmaker[AsyncSession], event_id: uuid.UUID) -> datetime:
    rows = await _q(owner, "SELECT window_closes_at FROM events WHERE id = :e", e=event_id)
    value: datetime = rows[0][0]
    return value


async def test_reminders_go_to_every_member_of_approved_teams_once_each(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=30))
    closes = await closes_at(owner, ids["event"])
    mail = InMemoryTransport()

    assert await remind(database, ids, mail, closes - timedelta(hours=25)) == 0
    assert await remind(database, ids, mail, closes - timedelta(hours=23)) == 2
    names = sorted(m.to.split("-")[0] for m in mail.outbox)
    assert names == ["lina", "maya"]  # not Dov (disabled), not Pat (team not approved)
    assert all(m.subject.startswith("AI access for Build Night Beirut ends ") for m in mail.outbox)
    assert await remind(database, ids, mail, closes - timedelta(hours=22)) == 0  # never twice
    assert await remind(database, ids, mail, closes - timedelta(minutes=50)) == 2
    assert [m.subject.startswith("1 hour left") for m in mail.outbox] == [False, False, True, True]
    assert await remind(database, ids, mail, closes - timedelta(minutes=10)) == 0
    assert await remind(database, ids, mail, closes + timedelta(minutes=1)) == 0

    rows = await _q(
        owner,
        "SELECT hours_before, status, window_closes_at FROM event_close_reminders"
        " WHERE event_id = :e ORDER BY hours_before",
        e=ids["event"],
    )
    assert [(r[0], r[1], r[2]) for r in rows] == [(1, "sent", closes)] * 2 + [
        (24, "sent", closes)
    ] * 2
    audit = await _q(
        owner,
        "SELECT action, actor_name, details->>'hours_before' FROM audit_events"
        " WHERE event_id = :e ORDER BY seq",
        e=ids["event"],
    )
    assert [tuple(a) for a in audit] == [("event.close_reminder_sent", "reminders", "24")] * 2 + [
        ("event.close_reminder_sent", "reminders", "1")
    ] * 2

    # In the member's export; gone 30 days after the event.
    async with owner() as db:
        exported = await export_reminders(db, ids["maya"])
        assert sorted(r["hours_before"] for r in exported) == [1, 24]
        assert await delete_old_reminders(db, datetime.now(UTC)) == 0
        await db.rollback()


async def test_a_late_reminder_skips_to_the_last_hour_one(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    ids = await seed(owner, closes_in=timedelta(minutes=40))
    mail = InMemoryTransport()
    assert await remind(database, ids, mail, datetime.now(UTC)) == 2
    assert all(m.subject.startswith("1 hour left") for m in mail.outbox)
    assert await remind(database, ids, mail, datetime.now(UTC)) == 0


async def test_an_extension_after_a_reminder_brings_one_with_the_new_time(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    ids = await seed(owner, closes_in=timedelta(minutes=40))
    mail = InMemoryTransport()
    assert await remind(database, ids, mail, datetime.now(UTC)) == 2
    first = {m.subject for m in mail.outbox}
    await _exec(
        owner,
        "UPDATE events SET window_closes_at = window_closes_at + interval '2 hours' WHERE id = :e",
        e=ids["event"],
    )
    closes = await closes_at(owner, ids["event"])
    assert await remind(database, ids, mail, datetime.now(UTC)) == 0  # nothing due yet
    assert await remind(database, ids, mail, closes - timedelta(minutes=30)) == 2
    assert await remind(database, ids, mail, closes - timedelta(minutes=20)) == 0
    second = {m.subject for m in mail.outbox[2:]}
    assert len(first) == len(second) == 1
    assert first != second  # the new closing time


async def test_the_day_before_reminder_is_never_later_than_twelve_hours_before(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=30))
    closes = await closes_at(owner, ids["event"])
    mail = InMemoryTransport()
    assert await remind(database, ids, mail, closes - timedelta(hours=11)) == 0
    assert await remind(database, ids, mail, closes - timedelta(minutes=55)) == 2
    assert all(m.subject.startswith("1 hour left") for m in mail.outbox)


class FlakyTransport(InMemoryTransport):
    def __init__(self, fail_for: str) -> None:
        super().__init__()
        self.fail_for = fail_for

    async def send(self, message: EmailMessage) -> None:
        if message.to.startswith(self.fail_for):
            raise EmailDeliveryError("SMTP delivery failed: SMTPServerDisconnected")
        await super().send(message)


async def test_a_failed_email_is_retried_and_the_others_are_not_resent(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    ids = await seed(owner, closes_in=timedelta(minutes=40))
    flaky = FlakyTransport("maya")
    with pytest.raises(ReminderDeliveryError):
        await remind(database, ids, flaky, datetime.now(UTC))
    assert [m.to.split("-")[0] for m in flaky.outbox] == ["lina"]
    mail = InMemoryTransport()
    assert await remind(database, ids, mail, datetime.now(UTC)) == 1
    assert [m.to.split("-")[0] for m in mail.outbox] == ["maya"]


# --- the team page's AI access times ------------------------------------------------------------


async def test_the_team_page_shows_the_current_window_to_members_only(
    owner: async_sessionmaker[AsyncSession], database: Database
) -> None:
    from pathcreators.event_close.window_view import NotFoundError, team_window

    ids = await seed(owner, closes_in=timedelta(hours=2))
    async with database.session() as db:
        seen = await team_window(db, ids["team"], ids["maya"], now=datetime.now(UTC))
    assert (seen.event_name, seen.timezone, seen.state, seen.closed_early) == (
        "Build Night Beirut",
        "Asia/Beirut",
        "open",
        False,
    )
    closed = await close_now(owner, ids["event"])
    async with database.session() as db:
        seen = await team_window(db, ids["team"], ids["maya"], now=datetime.now(UTC))
        assert (seen.closes_at, seen.state, seen.closed_early) == (closed, "closed", True)
        with pytest.raises(NotFoundError):  # Pat is on another team of the event
            await team_window(db, ids["team"], ids["pat"], now=datetime.now(UTC))
