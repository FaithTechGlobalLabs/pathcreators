"""E14.S5 on a real database, as the least-privilege app role: a member exports and deletes
their data (NFR-11). Audit entries are pseudonymised, not deleted.

The story demo is ``test_demo_export_then_delete_leaves_only_pseudonymised_records``. Quinn
fills in the intake (support needs, GitHub), has a builder sign-in, a device approval, a
repository invitation and a reminder, downloads the export and deletes the account. Then every
table of the database is searched for anything that could identify Quinn. What remains is
pseudonymised: the audit entries name a "Deleted account" placeholder and nothing links it to
Quinn. It runs twice: with GitHub taking the repository access away, and with GitHub refusing
(the documented exception: the GitHub id the sync needs to retry).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from pathcreators import outbox
from pathcreators.app import create_app
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.integrations.github import InMemoryGitHubClient
from pathcreators.integrations.github.errors import GitHubError
from pathcreators.integrations.github.memory import fake_user_id
from pathcreators.privacy.erasure import DELETED_EMAIL, DELETED_NAME
from pathcreators.privacy.retention import run_retention
from pathcreators.settings import get_settings
from pathcreators.team_repos.settings import TeamRepoSettings
from pathcreators.team_repos.sync import RepositoryWorker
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
QUINN = "quinn.privacy@example.org"
OTHER = "omar.other@example.org"
QUINN_NAME = "Quinn Zebulon-Marchetti"
QUINN_LOGIN = "quinn-zebulon"
DEVICE = "Quinns-Purple-MacBook"
TEMPLATE = "pathcreators-template"


@pytest.fixture(autouse=True)
async def quiet_outbox(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    get_settings.cache_clear()
    yield
    await outbox.stop_scheduled_retry()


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


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[AsyncConnection]:
    """The schema owner, to look at everything (and to try what only the owner could)."""
    engine = create_async_engine(migrated_database_url)
    async with engine.connect() as conn:
        yield conn
    await engine.dispose()


async def _sql(auth: AuthHarness, sql: str, **params: Any) -> list[Any]:
    async with (await _db(auth)).session() as db:
        result = await db.execute(text(sql), params)
        rows = list(result.all()) if getattr(result, "returns_rows", False) else []
        await db.commit()
        return rows


async def user_id_of(auth: AuthHarness, email: str) -> uuid.UUID:
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        return user.id


async def team_of_two(auth: AuthHarness, people: People, **event: Any) -> tuple[str, str]:
    """An event and Lamplight: Lena leads, Quinn is a member."""
    event_id = await make_event(auth, **event)
    leader = await people(LEADER)
    team_id: str = (await register(leader, event_id))["id"]
    token = await invite(auth, leader, team_id, QUINN)
    assert (await accept(await people(QUINN), token)).status_code == 200
    return event_id, team_id


async def deletion(client: AuthHarness, email: str = QUINN, code: str | None = None) -> Any:
    """Ask for the confirmation code by email, then delete with it (or with ``code``)."""
    if code is None:
        sent = await send(client, "POST", "/api/privacy/me/deletion/code")
        assert sent.status_code == 202, sent.text
        mail = client.last_mail(email)
        # Its own subject and no sign-in link: it's for deleting the account (#21).
        assert mail.subject == "Your code to delete your PathCreators account"
        assert "/sign-in/link" not in mail.text
        code = client.code_for(email)
    return await send(client, "POST", "/api/privacy/me/deletion", {"code": code})


async def find_everywhere(conn: AsyncConnection, needle: str) -> dict[str, int]:
    """Rows in any table (app and job queue) whose text contains ``needle``, by table."""
    tables = await conn.execute(
        text(
            "SELECT quote_ident(table_schema) || '.' || quote_ident(table_name)"
            " FROM information_schema.tables"
            " WHERE table_type = 'BASE TABLE' AND table_schema IN ('public', 'procrastinate')"
        )
    )
    found: dict[str, int] = {}
    for (table,) in tables.all():
        count = await conn.scalar(
            text(f"SELECT count(*) FROM {table} t WHERE strpos(lower(t::text), :n) > 0"),  # noqa: S608
            {"n": needle.lower()},
        )
        if count:
            found[table] = int(count)
    return found


# --- the demo ---------------------------------------------------------------------------------


@pytest.mark.parametrize("github_refuses", [False, True], ids=["github-ok", "github-refuses"])
async def test_demo_export_then_delete_leaves_only_pseudonymised_records(
    auth: AuthHarness,
    people: People,
    owner: AsyncConnection,
    monkeypatch: pytest.MonkeyPatch,
    github_refuses: bool,
) -> None:
    event_id, team_id = await team_of_two(auth, people)
    quinn = await people(QUINN)
    await ok(quinn, "PATCH", "/api/auth/me", {"display_name": QUINN_NAME})
    quinn_id = await user_id_of(auth, QUINN)
    needs = f"I need a quiet room and step-free access ({uuid.uuid4().hex[:12]})."

    # Quinn fills in the intake, GitHub included, and becomes a builder.
    github = InMemoryGitHubClient([QUINN_LOGIN, "lena-leads"])
    auth.app.state.github = github
    me_url = f"/api/intake/teams/{team_id}/me"
    await ok(quinn, "PATCH", me_url, {"skill_level": "some_experience", "needs": needs})
    saved = await ok(quinn, "PATCH", me_url, {"github_username": QUINN_LOGIN})
    assert saved["answers"]["github"]["verified"] is True
    await ok(quinn, "PATCH", f"/api/teams/{team_id}/members/{quinn_id}", {"is_builder": True})

    # Things other features keep about Quinn: a Creator sign-in, a repository invitation
    # (accepted on GitHub), an intake reminder.
    github_id = fake_user_id(QUINN_LOGIN)
    repo = await github.create_repo_from_template("lamplight", template=TEMPLATE)
    await github.invite_collaborator("lamplight", QUINN_LOGIN)
    github.accept("lamplight", QUINN_LOGIN)
    assert await github.is_collaborator("lamplight", QUINN_LOGIN)
    now = datetime.now(UTC)
    await _sql(
        auth,
        "INSERT INTO builder_tokens (token_hash, user_id, team_id, event_id, client_name,"
        " device_name, expires_at) VALUES (:h, :u, :t, :e, 'Creator 0.3.0 on macOS', :d, :x)",
        h=os.urandom(32),
        u=quinn_id,
        t=uuid.UUID(team_id),
        e=uuid.UUID(event_id),
        d=DEVICE,
        x=now + timedelta(days=40),
    )
    repo_id = uuid.uuid4()
    await _sql(
        auth,
        "INSERT INTO team_repositories (id, team_id, event_id, name, github_id, full_name,"
        " requested_at) VALUES (:id, :t, :e, 'lamplight', :g, :f, now())",
        id=repo_id,
        t=uuid.UUID(team_id),
        e=uuid.UUID(event_id),
        g=repo.id,
        f=f"{repo.owner}/{repo.name}",
    )
    await _sql(
        auth,
        "INSERT INTO team_repo_collaborators (repository_id, user_id, github_user_id,"
        " github_login, status, accepted_at, accepted_login, auto_invite, resend_count, attempts)"
        " VALUES (:r, :u, :g, :l, 'accepted', now(), :l, true, 0, 0)",
        r=repo_id,
        u=quinn_id,
        g=github_id,
        l=QUINN_LOGIN,
    )
    await _sql(
        auth,
        "INSERT INTO intake_reminders (event_id, team_id, user_id, days_before, status, sent_at)"
        " VALUES (:e, :t, :u, 7, 'sent', now())",
        e=uuid.UUID(event_id),
        t=uuid.UUID(team_id),
        u=quinn_id,
    )

    await _sql(
        auth,
        "INSERT INTO device_authorizations (device_code_hash, user_code_hash, client_id,"
        " client_name, device_name, status, expires_at, interval_seconds, decided_at,"
        " decided_by_user_id, team_id, event_id) VALUES (:d, :c, 'creator', 'Creator 0.3.0',"
        " :n, 'approved', now() + interval '10 minutes', 5, now(), :u, :t, :e)",
        d=os.urandom(32),
        c=os.urandom(32),
        n=DEVICE,
        u=quinn_id,
        t=uuid.UUID(team_id),
        e=uuid.UUID(event_id),
    )
    await _sql(
        auth,
        "INSERT INTO team_projects (team_id, summary, updated_by_user_id)"
        " VALUES (:t, 'A prayer-request app', :u)",
        t=uuid.UUID(team_id),
        u=quinn_id,
    )

    # 1. Quinn downloads everything PathCreators holds about them.
    exported = await send(quinn, "POST", "/api/privacy/me/export")
    assert exported.status_code == 200, exported.text
    assert "attachment" in exported.headers["content-disposition"]
    assert exported.headers["cache-control"] == "no-store"
    data = exported.json()
    assert data["format"] == "pathcreators.personal-data/1"
    assert data["account"]["email"] == QUINN
    assert data["account"]["display_name"] == QUINN_NAME
    assert data["sign_in_identities"][0]["email"] == QUINN
    assert data["sessions"], "the open sessions are listed (never a token)"
    assert all("token" not in key for s in data["sessions"] for key in s)
    assert [(m["team_name"], m["role"], m["is_builder"]) for m in data["memberships"]] == [
        ("Lamplight", "member", True)
    ]
    assert data["intake"][0]["needs"] == needs
    by_source = {g["source"]: g for g in data["github"]}
    assert by_source["intake"]["github_username"] == QUINN_LOGIN
    assert by_source["intake"]["verified"] is True
    assert by_source["repository"]["status"] == "accepted"
    assert data["builder_sign_ins"][0]["device_name"] == DEVICE
    assert data["intake_reminders"][0]["days_before"] == 7
    assert data["email_invites"][0]["sent_to"] == QUINN
    actions = {(e["action"], e["by"]) for e in data["audit_entries"]}
    assert ("team.member_joined", "you") in actions or ("team.invite_accepted", "you") in actions
    assert ("team.member_updated", "you") in actions
    assert all(
        e["by"] in {"you", "another person"} or e["by"].startswith("system")
        for e in data["audit_entries"]
    )
    # The export is audited, by id only.
    audited = await _sql(
        auth,
        "SELECT details::text FROM audit_events WHERE action = 'account.exported'"
        " AND target_id = :u",
        u=str(quinn_id),
    )
    assert len(audited) == 1
    assert QUINN not in audited[0][0]

    # The search below finds what is there (so finding nothing later means something).
    assert "public.users" in await find_everywhere(owner, str(quinn_id))
    assert "public.intakes" in await find_everywhere(owner, needs)
    assert "public.team_repo_collaborators" in await find_everywhere(owner, str(github_id))
    assert "public.builder_tokens" in await find_everywhere(owner, DEVICE)

    # 2. Nothing stands in the way, but it takes a fresh code from Quinn's inbox.
    check = await ok(quinn, "GET", "/api/privacy/me/deletion")
    assert check == {"can_delete": True, "blockers": []}
    problem(await deletion(quinn, code="000000"), 422, "invalid_code")
    assert await user_id_of(auth, QUINN) == quinn_id

    # 3. Quinn deletes the account. The session ends with it.
    deleted = await deletion(quinn)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": True}
    assert "pc_session" in deleted.headers.get("set-cookie", "")
    assert (await quinn.client.get("/api/auth/me")).status_code == 401

    # 4. The background work the leave set in motion: the outbox, then the repository sync
    #    takes Quinn's access away on GitHub, then retention scrubs what the sync audited.
    database: Database = auth.app.state.database
    await outbox.drain(database)
    if github_refuses:

        async def refuse(repo: str, username: str) -> None:
            raise GitHubError("GitHub answered 403")

        monkeypatch.setattr(github, "remove_collaborator", refuse)
    worker = RepositoryWorker(
        github, None, get_settings(TeamRepoSettings), org=github.org, template=TEMPLATE
    )
    await worker.sync_members(database, uuid.UUID(team_id))
    left_on_github = await _sql(
        auth,
        "SELECT status, github_login FROM team_repo_collaborators WHERE repository_id = :r",
        r=repo_id,
    )
    if github_refuses:
        # GitHub refused: the access isn't gone yet, so the row stays (under the placeholder)
        # and is retried with backoff. After PATHCREATORS_PRIVACY_GITHUB_REMOVAL_DAYS the login
        # is dropped and the row flagged for a person.
        assert await github.is_collaborator("lamplight", QUINN_LOGIN)
        assert left_on_github == [("removal_failed", QUINN_LOGIN)]
        monkeypatch.setenv("PATHCREATORS_PRIVACY_GITHUB_REMOVAL_DAYS", "0")
        get_settings.cache_clear()
    else:
        assert not await github.is_collaborator("lamplight", QUINN_LOGIN)
        assert left_on_github == []
    await run_retention(database, names=["audit.erased_details", "github.stuck_removals"])

    # 5. Nothing that identifies Quinn is left, except, while GitHub refuses, the numeric GitHub
    #    id the sync needs to retry (on the placeholder's row, the login dropped).
    for needle in (str(quinn_id), QUINN, QUINN_NAME, QUINN_LOGIN, needs, DEVICE):
        assert await find_everywhere(owner, needle) == {}, needle
    still_on_github = {"public.team_repo_collaborators": 1} if github_refuses else {}
    assert await find_everywhere(owner, str(github_id)) == still_on_github
    updated_by = await _sql(
        auth,
        "SELECT updated_by_user_id FROM team_projects WHERE team_id = :t",
        t=uuid.UUID(team_id),
    )
    assert updated_by == [(None,)]  # the team keeps its summary, not who wrote it

    # What remains: a placeholder with no personal data, and the audit history under it.
    placeholder = (
        await owner.execute(
            text(
                "SELECT u.id, u.disabled_at IS NOT NULL FROM users u"
                " JOIN audit_events a ON a.target_id = u.id::text"
                " WHERE a.action = 'account.deleted' AND u.email = :e AND u.display_name = :n"
                " ORDER BY a.seq DESC LIMIT 1"
            ),
            {"e": DELETED_EMAIL, "n": DELETED_NAME},
        )
    ).one()
    pseudonym, disabled = placeholder
    assert disabled
    history = (
        await owner.execute(
            text(
                "SELECT action, actor_user_id = :p, details FROM audit_events"
                " WHERE actor_user_id = :p OR target_id = :ps ORDER BY seq"
            ),
            {"p": pseudonym, "ps": str(pseudonym)},
        )
    ).all()
    actions_now = [a for a, _, _ in history]
    for expected in (
        "team.member_updated",
        "account.exported",
        "team.member_left",
        "account.deleted",
        "audit.pseudonymised",
    ):
        assert expected in actions_now
    deleted_entry = next(d for a, _, d in history if a == "account.deleted")
    assert deleted_entry["initiated_by"] == "self"
    assert deleted_entry["memberships_left"] == 1
    if not github_refuses:
        removed = next(d for a, _, d in history if a == "team_repository.member_removed")
        assert removed["github_user_id"] == "[removed]"
    # Lena's team carries on without Quinn.
    leader = await people(LEADER)
    members = (await ok(leader, "GET", f"/api/teams/{team_id}"))["members"]
    assert [m["display_name"] for m in members] == ["Lena Leader"]

    # The address is free: signing in again makes a brand-new, unrelated account.
    async with auth.from_ip("10.8.8.8") as again:
        await again.sign_in(QUINN)
        assert (await again.client.get("/api/auth/me")).json()["id"] != str(quinn_id)


# --- guards: hand over first ------------------------------------------------------------------


async def test_a_leader_with_members_hands_over_first(auth: AuthHarness, people: People) -> None:
    _, team_id = await team_of_two(auth, people)
    lena = await people(LEADER)
    check = await ok(lena, "GET", "/api/privacy/me/deletion")
    assert check["can_delete"] is False
    assert [(b["code"], b["team_id"]) for b in check["blockers"]] == [("leads_team", team_id)]
    refused = await deletion(lena, LEADER)
    message = problem(refused, 409, "deletion_blocked")
    assert message.startswith("You lead Lamplight. Make someone else the team leader")
    assert refused.json()["detail"]["blockers"][0]["code"] == "leads_team"
    assert (await lena.client.get("/api/auth/me")).status_code == 200  # nothing happened

    quinn_id = await user_id_of(auth, QUINN)
    await ok(lena, "POST", f"/api/teams/{team_id}/leader", {"user_id": str(quinn_id)})
    assert (await deletion(lena, LEADER)).status_code == 200
    quinn = await people(QUINN)
    team = await ok(quinn, "GET", f"/api/teams/{team_id}")
    assert team["leader_user_id"] == str(quinn_id)
    assert [m["display_name"] for m in team["members"]] == ["Quinn Privacy"]


async def test_the_only_member_withdraws_the_team_first(auth: AuthHarness, people: People) -> None:
    event_id = await make_event(auth)
    lena = await people(LEADER)
    team_id = (await register(lena, event_id))["id"]
    check = await ok(lena, "GET", "/api/privacy/me/deletion")
    assert [b["code"] for b in check["blockers"]] == ["only_member"]
    assert "Withdraw the team" in check["blockers"][0]["message"]

    await ok(lena, "POST", f"/api/teams/{team_id}/withdraw")
    assert (await deletion(lena, LEADER)).status_code == 200
    # The withdrawn team still records who led it: the placeholder.
    rows = await _sql(
        auth,
        "SELECT u.email, u.display_name FROM teams t JOIN users u ON u.id = t.leader_user_id"
        " WHERE t.id = :t",
        t=uuid.UUID(team_id),
    )
    assert rows == [(DELETED_EMAIL, DELETED_NAME)]


@pytest.mark.parametrize(
    ("role", "scoped", "code"),
    [
        (Role.ADMIN, False, "admin_role"),
        (Role.EVENT_MANAGER, False, "event_manager_role"),
        (Role.EVENT_MANAGER, True, "event_manager_role"),
    ],
)
async def test_admins_and_event_managers_give_up_their_role_first(
    auth: AuthHarness, people: People, role: Role, scoped: bool, code: str
) -> None:
    event_id = uuid.UUID(await make_event(auth)) if scoped else None
    client = await people(OTHER)
    async with (await _db(auth)).session() as db:
        user = await find_user_by_email(db, OTHER)
        assert user is not None
        await grant_role(db, user.id, role, event_id=event_id)
        await db.commit()
    check = await ok(client, "GET", "/api/privacy/me/deletion")
    assert [b["code"] for b in check["blockers"]] == [code]
    problem(await deletion(client, OTHER), 409, "deletion_blocked")


# --- after the event started, and after it ended ----------------------------------------------


async def test_once_the_event_started_the_member_still_leaves(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_of_two(auth, people)
    quinn = await people(QUINN)
    quinn_id = await user_id_of(auth, QUINN)
    await start_event_now(auth, event_id)
    # The ordinary leave is closed now...
    problem(
        await send(quinn, "DELETE", f"/api/teams/{team_id}/members/{quinn_id}"),
        409,
        "registration_closed",
    )
    # ...but deleting the account takes Quinn off the team the same way.
    assert (await deletion(quinn)).status_code == 200
    left = await _sql(
        auth,
        "SELECT actor_user_id, details FROM audit_events WHERE team_id = :t"
        " AND action = 'team.member_left' ORDER BY seq DESC LIMIT 1",
        t=uuid.UUID(team_id),
    )
    pseudonym, details = left[0]
    assert details["reason"] == "account_deleted"
    assert pseudonym != quinn_id
    # The domain event names the pseudonym, never the deleted id.
    events = await _sql(
        auth,
        "SELECT payload FROM outbox_events WHERE team_id = :t AND type = 'team.member_left'",
        t=uuid.UUID(team_id),
    )
    assert [e[0]["user_id"] for e in events] == [str(pseudonym)]
    assert await _sql(auth, "SELECT 1 FROM memberships WHERE user_id = :u", u=quinn_id) == []


async def test_a_leader_can_go_once_the_event_ended(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await team_of_two(auth, people)
    await _sql(
        auth,
        "UPDATE events SET starts_at = now() - interval '2 days',"
        " window_opens_at = now() - interval '2 days',"
        " build_starts_at = now() - interval '47 hours',"
        " window_closes_at = now() - interval '43 hours',"
        " ends_at = now() - interval '42 hours' WHERE id = :id",
        id=uuid.UUID(event_id),
    )
    lena = await people(LEADER)
    assert (await ok(lena, "GET", "/api/privacy/me/deletion"))["can_delete"] is True
    assert (await deletion(lena, LEADER)).status_code == 200
    rows = await _sql(
        auth,
        "SELECT u.display_name FROM teams t JOIN users u ON u.id = t.leader_user_id"
        " WHERE t.id = :t",
        t=uuid.UUID(team_id),
    )
    assert rows == [(DELETED_NAME,)]
    quinn = await people(QUINN)
    assert [
        m["display_name"] for m in (await ok(quinn, "GET", f"/api/teams/{team_id}"))["members"]
    ] == ["Quinn Privacy"]


async def test_waiting_domain_events_name_the_pseudonym_without_github_ids(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team_of_two(auth, people)
    quinn = await people(QUINN)
    quinn_id = await user_id_of(auth, QUINN)
    waiting, handled = uuid.uuid4(), uuid.uuid4()
    payload = (
        f'{{"team_id": "{team_id}", "user_id": "{quinn_id}", "github_user_id": 777001,'
        ' "previous_github_user_id": 777002}'
    )
    for row_id, dispatched in ((waiting, None), (handled, datetime.now(UTC))):
        await _sql(
            auth,
            "INSERT INTO outbox_events (id, type, payload, team_id, event_id, dispatched_at)"
            " VALUES (:id, 'intake.github_verified', CAST(:p AS jsonb), :t, :e, :d)",
            id=row_id,
            p=payload,
            t=uuid.UUID(team_id),
            e=uuid.UUID(event_id),
            d=dispatched,
        )
    # Keep the waiting one waiting while the account goes.
    await _sql(
        auth,
        "UPDATE outbox_events SET next_attempt_at = now() + interval '1 hour' WHERE id = :id",
        id=waiting,
    )
    assert (await deletion(quinn)).status_code == 200
    rows = await _sql(
        auth, "SELECT id, payload FROM outbox_events WHERE id IN (:w, :h)", w=waiting, h=handled
    )
    assert [r[0] for r in rows] == [waiting]  # the handled one is gone
    rewritten = rows[0][1]
    assert rewritten["user_id"] != str(quinn_id)
    assert rewritten["github_user_id"] is None
    assert rewritten["previous_github_user_id"] is None
    placeholder = await _sql(
        auth, "SELECT display_name FROM users WHERE id = :p", p=uuid.UUID(rewritten["user_id"])
    )
    assert placeholder == [(DELETED_NAME,)]


# --- the export shows nobody else ------------------------------------------------------------


async def _export(client: AuthHarness) -> dict[str, Any]:
    response = await send(client, "POST", "/api/privacy/me/export")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def test_a_leadership_transfer_shows_you_and_another_member(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_of_two(auth, people)
    lena, quinn = await people(LEADER), await people(QUINN)
    lena_id, quinn_id = await user_id_of(auth, LEADER), await user_id_of(auth, QUINN)
    await ok(lena, "POST", f"/api/teams/{team_id}/leader", {"user_id": str(quinn_id)})

    data = await _export(quinn)
    transfer = next(e for e in data["audit_entries"] if e["action"] == "team.leader_transferred")
    assert transfer["by"] == "another member"
    assert transfer["details"] == {"from_user_id": "another member", "to_user_id": "you"}
    assert str(lena_id) not in str(data)


async def test_a_removal_shows_another_member_to_the_leader(
    auth: AuthHarness, people: People
) -> None:
    _, team_id = await team_of_two(auth, people)
    lena = await people(LEADER)
    quinn_id = await user_id_of(auth, QUINN)
    await ok(lena, "DELETE", f"/api/teams/{team_id}/members/{quinn_id}")

    data = await _export(lena)
    removed = next(e for e in data["audit_entries"] if e["action"] == "team.member_removed")
    assert removed["by"] == "you"
    assert removed["target_type"] == "user"
    assert removed["target_id"] == "another member"
    assert str(quinn_id) not in str(data)


async def test_exports_are_limited_per_member(auth: AuthHarness, people: People) -> None:
    quinn = await people(QUINN)
    for _ in range(3):
        await _export(quinn)
    problem(await send(quinn, "POST", "/api/privacy/me/export"), 429, "too_many_exports")
    other = await people(OTHER)
    await _export(other)  # per member, not global


async def test_signed_out_people_get_401(auth: AuthHarness) -> None:
    await auth.refresh_csrf()
    assert (await auth.client.get("/api/privacy/me/deletion")).status_code == 401
    assert (await auth.post("/api/privacy/me/export")).status_code == 401


async def test_export_and_delete_need_the_csrf_token(auth: AuthHarness, people: People) -> None:
    quinn = await people(QUINN)
    for url, body in (
        ("/api/privacy/me/export", None),
        ("/api/privacy/me/deletion", {"code": "123456"}),
    ):
        response = await quinn.client.post(url, json=body)
        problem(response, 403, "csrf_failed")
    assert (await quinn.client.get("/api/auth/me")).status_code == 200
