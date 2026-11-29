"""Retention policies, the personal-data extension point and the admin command (E14.S5,
NFR-11), on a real database as the least-privilege app role (the worker's)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.privacy import cli, personal_data_source, retention_policy
from pathcreators.privacy.erasure import delete_account
from pathcreators.privacy.export import build_export
from pathcreators.privacy.registry import load_personal_data, policies, sources
from pathcreators.privacy.retention import RetentionFailedError, run_retention
from pathcreators.settings import get_settings
from tests.db._auth_support import truncate
from tests.db._events_support import insert_event

NOW = datetime.now(UTC).replace(microsecond=0)
INTAKE_POLICIES = ["intake.needs", "intake.answers"]


@pytest.fixture
async def database(app_database_url: str, migrated_database_url: str) -> AsyncIterator[Database]:
    await truncate(migrated_database_url)
    db = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert db is not None
    yield db
    await db.dispose()


async def _exec(database: Database, sql: str, **params: Any) -> list[Any]:
    async with database.session() as db:
        result = await db.execute(text(sql), params)
        rows = list(result.all()) if getattr(result, "returns_rows", False) else []
        await db.commit()
        return rows


async def _event(db: AsyncSession, ends: datetime) -> uuid.UUID:
    event_id = await insert_event(db)
    starts = ends - timedelta(hours=6)
    await db.execute(
        text(
            "UPDATE events SET starts_at = :s, window_opens_at = :s, build_starts_at = :b,"
            " window_closes_at = :w, ends_at = :e WHERE id = :id"
        ),
        {
            "id": event_id,
            "s": starts,
            "b": starts + timedelta(minutes=30),
            "w": ends - timedelta(minutes=30),
            "e": ends,
        },
    )
    return event_id


async def member_with_intake(database: Database, *, event_ended: timedelta) -> dict[str, Any]:
    """A user on a team of an event that ended ``event_ended`` ago (negative: in the future),
    with an intake (support needs, a verified GitHub account) and a reminder."""
    user_id, team_id, membership_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with database.session() as db:
        event_id = await _event(db, NOW - event_ended)
        await db.execute(
            text("INSERT INTO users (id, email, display_name) VALUES (:u, :e, 'Test Person')"),
            {"u": user_id, "e": f"{user_id.hex[:8]}@example.org"},
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:t, :e, 'Team', :u, 'approved')"
            ),
            {"t": team_id, "e": event_id, "u": user_id},
        )
        await db.execute(
            text(
                "INSERT INTO memberships (id, team_id, event_id, user_id, role, is_builder)"
                " VALUES (:m, :t, :e, :u, 'leader', true)"
            ),
            {"m": membership_id, "t": team_id, "e": event_id, "u": user_id},
        )
        await db.execute(
            text(
                "INSERT INTO intakes (membership_id, needs, github_username, github_user_id,"
                " github_verified) VALUES (:m, 'needs a ramp', :g, 4242, true)"
            ),
            {"m": membership_id, "g": f"gh-{user_id.hex[:6]}"},
        )
        await db.execute(
            text(
                "INSERT INTO intake_reminders (event_id, team_id, user_id, days_before, status)"
                " VALUES (:e, :t, :u, 7, 'sent')"
            ),
            {"e": event_id, "t": team_id, "u": user_id},
        )
        await db.commit()
    return {"user_id": user_id, "membership_id": membership_id, "event_id": event_id}


async def intake_of(database: Database, membership_id: uuid.UUID) -> tuple[Any, ...] | None:
    rows = await _exec(
        database,
        "SELECT needs, github_username FROM intakes WHERE membership_id = :m",
        m=membership_id,
    )
    return tuple(rows[0]) if rows else None


async def retention_audit(database: Database) -> dict[str, int]:
    rows = await _exec(
        database,
        "SELECT target_id, (details->>'removed')::int FROM audit_events"
        " WHERE action = 'privacy.retention_applied' AND at >= :since ORDER BY seq",
        since=NOW - timedelta(minutes=5),
    )
    found: dict[str, int] = {}
    for policy, removed in rows:
        found[policy] = found.get(policy, 0) + removed
    return found


# --- intake -----------------------------------------------------------------------------------


async def test_needs_go_when_the_event_ends_and_the_intake_30_days_later(
    database: Database,
) -> None:
    long_ago = await member_with_intake(database, event_ended=timedelta(days=31))
    recent = await member_with_intake(database, event_ended=timedelta(days=2))
    coming = await member_with_intake(database, event_ended=-timedelta(days=10))
    before = await retention_audit(database)

    outcomes = await run_retention(database, names=INTAKE_POLICIES)
    # Policies run in name order: the old intake is gone before needs are cleared.
    assert {o.policy: o.removed for o in outcomes} == {"intake.answers": 2, "intake.needs": 1}

    assert await intake_of(database, long_ago["membership_id"]) is None
    assert await intake_of(database, recent["membership_id"]) == (None, recent_login(recent))
    assert await intake_of(database, coming["membership_id"]) == (
        "needs a ramp",
        recent_login(coming),
    )
    reminders = await _exec(database, "SELECT event_id FROM intake_reminders")
    assert {r[0] for r in reminders} == {recent["event_id"], coming["event_id"]}
    # Audited by policy and count, nothing else.
    after = await retention_audit(database)
    assert after.get("intake.needs", 0) - before.get("intake.needs", 0) == 1
    assert after.get("intake.answers", 0) - before.get("intake.answers", 0) == 2

    # Idempotent: nothing more to do, nothing more audited.
    again = await run_retention(database, names=INTAKE_POLICIES)
    assert [o.removed for o in again] == [0, 0]
    assert await retention_audit(database) == after


def recent_login(member: dict[str, Any]) -> str:
    return f"gh-{member['user_id'].hex[:6]}"


async def test_periods_are_configuration(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    recent = await member_with_intake(database, event_ended=timedelta(days=2))
    monkeypatch.setenv("PATHCREATORS_PRIVACY_INTAKE_DAYS", "1")
    get_settings.cache_clear()
    await run_retention(database, names=["intake.answers"])
    assert await intake_of(database, recent["membership_id"]) is None


async def test_a_dry_run_counts_and_changes_nothing(database: Database) -> None:
    member = await member_with_intake(database, event_ended=timedelta(days=31))
    outcomes = {o.policy: o for o in await run_retention(database, dry_run=True)}
    assert outcomes["intake.needs"].removed == 1
    assert outcomes["intake.answers"].removed == 2  # the intake and its reminder
    assert outcomes["auth.sessions"].skipped == "not counted in a dry run"
    assert await intake_of(database, member["membership_id"]) == (
        "needs a ramp",
        recent_login(member),
    )


# --- operational logs -------------------------------------------------------------------------


async def test_old_events_deliveries_and_invites_go(database: Database) -> None:
    days = timedelta(days=1)
    events = {
        "handled_old": ("dispatched_at", NOW - 31 * days),
        "handled_new": ("dispatched_at", NOW - 1 * days),
        "failed_recent": ("failed_at", NOW - 31 * days),
        "failed_old": ("failed_at", NOW - 91 * days),
        "waiting_old": (None, None),
    }
    ids = {}
    for name, (column, when) in events.items():
        ids[name] = uuid.uuid4()
        extra = f", {column}" if column else ""
        values = ", :when" if column else ""
        await _exec(
            database,
            f"INSERT INTO outbox_events (id, type, payload, occurred_at{extra})"  # noqa: S608
            f" VALUES (:id, 'team.member_left', '{{}}'::jsonb, :old{values})",
            id=ids[name],
            old=NOW - 100 * days,
            **({"when": when} if column else {}),
        )
    await _exec(
        database,
        "INSERT INTO outbox_deliveries (outbox_event_id, subscriber) VALUES (:id, 'x')",
        id=ids["handled_old"],
    )
    await _exec(
        database,
        "INSERT INTO github_webhook_deliveries (guid, event, received_at) VALUES"
        " ('old-guid', 'member', :old), ('new-guid', 'member', now())",
        old=NOW - 31 * days,
    )
    member = await member_with_intake(database, event_ended=-timedelta(days=10))
    team = (
        await _exec(
            database, "SELECT team_id FROM memberships WHERE id = :m", m=member["membership_id"]
        )
    )[0][0]
    for email, expires in (("old@example.org", NOW - 31 * days), ("live@example.org", NOW + days)):
        await _exec(
            database,
            "INSERT INTO team_invites (team_id, kind, token_hash, email, expires_at)"
            " VALUES (:t, 'email', :h, :e, :x)",
            t=team,
            h=os.urandom(32),
            e=email,
            x=expires,
        )

    outcomes = {
        o.policy: o.removed
        for o in await run_retention(
            database, names=["outbox.events", "github.webhook_deliveries", "teams.email_invites"]
        )
    }
    assert outcomes == {
        "outbox.events": 2,
        "github.webhook_deliveries": 1,
        "teams.email_invites": 1,
    }
    left = {r[0] for r in await _exec(database, "SELECT id FROM outbox_events")}
    assert left >= {ids["handled_new"], ids["failed_recent"], ids["waiting_old"]}
    assert not left & {ids["handled_old"], ids["failed_old"]}
    guids = {r[0] for r in await _exec(database, "SELECT guid FROM github_webhook_deliveries")}
    assert "new-guid" in guids
    assert "old-guid" not in guids
    assert await _exec(database, "SELECT email FROM team_invites") == [("live@example.org",)]
    # The synthetic events have no real payload: never leave them for a later test's
    # dispatcher (outbox_events isn't cleared between tests, and their subscribers would fail).
    await _exec(database, "DELETE FROM outbox_events WHERE id = ANY(:ids)", ids=list(ids.values()))


async def test_big_backlogs_go_in_batches(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathcreators.privacy import personal_data as builtin

    monkeypatch.setattr(builtin, "BATCH", 2)
    for i in range(5):
        await _exec(
            database,
            "INSERT INTO github_webhook_deliveries (guid, event, received_at)"
            " VALUES (:g, 'member', :old)",
            g=f"batch-{i}-{uuid.uuid4().hex[:6]}",
            old=NOW - timedelta(days=40),
        )
    outcomes = await run_retention(database, names=["github.webhook_deliveries"])
    assert outcomes[0].removed is not None
    assert outcomes[0].removed >= 5
    left = await _exec(
        database, "SELECT guid FROM github_webhook_deliveries WHERE guid LIKE 'batch-%'"
    )
    assert left == []


async def test_a_login_github_keeps_refusing_to_remove_is_dropped_and_flagged(
    database: Database,
) -> None:
    member = await member_with_intake(database, event_ended=-timedelta(days=10))
    team = (
        await _exec(
            database, "SELECT team_id FROM memberships WHERE id = :m", m=member["membership_id"]
        )
    )[0][0]
    repo = uuid.uuid4()
    await _exec(
        database,
        "INSERT INTO team_repositories (id, team_id, event_id, name, requested_at)"
        " VALUES (:r, :t, :e, :n, now())",
        r=repo,
        t=team,
        e=member["event_id"],
        n=f"stuck-{repo.hex[:8]}",
    )
    for login, status, age in (
        ("stuck-old", "removal_failed", 8),
        ("stuck-new", "removal_failed", 1),
        ("still-member", "accepted", 30),
    ):
        await _exec(
            database,
            "INSERT INTO team_repo_collaborators (repository_id, github_user_id, github_login,"
            " status, auto_invite, resend_count, attempts, created_at, updated_at)"
            " VALUES (:r, :g, :l, :s, true, 0, 1, :at, :at)",
            r=repo,
            g=abs(hash(login)) % 10_000_000,
            l=login,
            s=status,
            at=NOW - timedelta(days=age),
        )
    outcomes = {
        o.policy: o.removed for o in await run_retention(database, names=["github.stuck_removals"])
    }
    assert outcomes == {"github.stuck_removals": 1}
    rows = dict(
        await _exec(
            database,
            "SELECT github_login, last_error FROM team_repo_collaborators WHERE repository_id = :r",
            r=repo,
        )
    )
    assert "stuck-old" not in rows
    assert "by hand" in rows["[removed]"]
    assert set(rows) == {"[removed]", "stuck-new", "still-member"}


# --- the extension point ----------------------------------------------------------------------


@pytest.fixture
def scratch_registry() -> Iterator[None]:
    load_personal_data()
    before_policies = {p.name for p in policies.all()}
    before_sources = {s.name for s in sources.all()}
    yield
    for p in policies.all():
        if p.name not in before_policies:
            policies.remove(p.name)
    for s in sources.all():
        if s.name not in before_sources:
            sources.remove(s.name)


@pytest.mark.usefixtures("scratch_registry")
async def test_a_failing_policy_does_not_stop_the_others(database: Database) -> None:
    member = await member_with_intake(database, event_ended=timedelta(days=31))

    @retention_policy("test.broken", description="always fails")
    async def broken(db: AsyncSession, now: datetime) -> int:
        raise RuntimeError("boom")

    with pytest.raises(RetentionFailedError, match=r"test\.broken"):
        await run_retention(database, names=["test.broken", *INTAKE_POLICIES])
    assert await intake_of(database, member["membership_id"]) is None


@pytest.mark.usefixtures("scratch_registry")
async def test_a_feature_adds_retention_export_and_erase(database: Database) -> None:
    """How E06.S3 (usage records) or E13 plugs in: one ``personal_data.py``."""
    member = await member_with_intake(database, event_ended=timedelta(days=1))
    user_id = member["user_id"]
    erased: list[uuid.UUID] = []

    @retention_policy("test.usage", description="usage rows after 90 days")
    async def usage(db: AsyncSession, now: datetime) -> int:
        return 3

    async def export(db: AsyncSession, who: uuid.UUID) -> object:
        return [{"tokens": 10, "for": str(who)}]

    async def erase(db: AsyncSession, who: uuid.UUID) -> int:
        erased.append(who)
        return 1

    personal_data_source("test-usage", export=export, erase=erase)
    scheduled = {o.policy: o.removed for o in await run_retention(database, scheduled_only=True)}
    assert scheduled["test.usage"] == 3
    assert "auth.sessions" not in scheduled  # the auth purge keeps its own hourly job

    async with database.session() as db:
        document = await build_export(db, user_id, now=NOW)
        assert document["other"]["test-usage"] == [{"tokens": 10, "for": str(user_id)}]
        result = await delete_account(db, user_id, now=datetime.now(UTC))
        await db.commit()
    assert erased == [user_id]
    assert result.counts["other:test-usage"] == 1


# --- the admin command ------------------------------------------------------------------------


@pytest.fixture
def cli_env(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> str:
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", app_database_url)
    asyncio.run(truncate(migrated_database_url))
    return app_database_url


def _seed_member_by_email(database_url: str, email: str) -> uuid.UUID:
    from pathcreators.domain.users.service import ensure_user_for_email

    async def run() -> uuid.UUID:
        database = Database.from_settings(DatabaseSettings(database_url=SecretStr(database_url)))
        assert database is not None
        async with database.session() as db:
            user, _ = await ensure_user_for_email(db, email)
            await db.commit()
            user_id = user.id
        await database.dispose()
        return user_id

    return asyncio.run(run())


def _query(database_url: str, sql: str, **params: Any) -> list[Any]:
    async def run() -> list[Any]:
        database = Database.from_settings(DatabaseSettings(database_url=SecretStr(database_url)))
        assert database is not None
        try:
            return await _exec(database, sql, **params)
        finally:
            await database.dispose()

    return asyncio.run(run())


def test_admin_exports_then_deletes_a_member(
    cli_env: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    email = "rosa.request@example.org"
    user_id = _seed_member_by_email(cli_env, email)

    out = tmp_path / "rosa.json"
    assert cli.main(["export", "--email", email, "--out", str(out)]) == 0
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    document = json.loads(out.read_text())
    assert document["account"]["email"] == email
    assert "readable by you only" in capsys.readouterr().err

    assert cli.main(["check", "--email", email]) == 0
    assert "can be deleted now" in capsys.readouterr().out
    assert cli.main(["delete", "--email", email]) == 1
    assert "--yes" in capsys.readouterr().out
    assert _query(cli_env, "SELECT 1 FROM users WHERE id = :u", u=user_id) == [(1,)]

    assert cli.main(["delete", "--email", email, "--yes"]) == 0
    said = capsys.readouterr().out
    assert "Deleted. The audit log now names this account " in said
    assert "details_removed" not in said  # no count is mistaken for personal data
    assert _query(cli_env, "SELECT 1 FROM users WHERE id = :u", u=user_id) == []
    entries = _query(
        cli_env,
        "SELECT action, actor_name, details->>'initiated_by' FROM audit_events"
        " WHERE action IN ('account.exported', 'account.deleted')"
        " AND target_id = (SELECT target_id FROM audit_events WHERE action = 'account.deleted'"
        " ORDER BY seq DESC LIMIT 1) ORDER BY seq",
    )
    assert entries == [
        ("account.exported", "admin-command", None),
        ("account.deleted", "admin-command", "admin"),
    ]
    assert cli.main(["export", "--email", email, "--out", "-"]) == 1
    assert "Nobody signs in with that address" in capsys.readouterr().err


def test_admin_sees_why_an_account_cant_go_yet(
    cli_env: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from pathcreators.domain.users.cli import main as users_main

    email = "ada.admin@example.org"
    assert users_main(["grant", "--email", email, "--role", "admin"]) == 0
    capsys.readouterr()
    assert cli.main(["check", "--email", email]) == 1
    assert "[admin_role]" in capsys.readouterr().out
    assert cli.main(["delete", "--email", email, "--yes"]) == 1
    assert "[admin_role]" in capsys.readouterr().out


def test_admin_runs_retention_and_lists_policies(
    cli_env: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["policies"]) == 0
    listed = capsys.readouterr().out
    for name in ("intake.needs", "intake.answers", "outbox.events", "auth.sessions"):
        assert name in listed
    assert cli.main(["retention", "--dry-run"]) == 0
    dry = capsys.readouterr().out
    lines = {line.split()[0]: line for line in dry.splitlines() if line.strip()}
    assert lines["intake.needs"].endswith("would remove 0")
    assert lines["auth.sessions"].endswith("skipped: not counted in a dry run")
    assert cli.main(["retention", "--policy", "intake.needs"]) == 0
    assert "removed 0" in capsys.readouterr().out
    assert cli.main(["retention", "--policy", "nope"]) == 2
