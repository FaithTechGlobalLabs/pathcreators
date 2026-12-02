"""/api/team-readiness on a real database, as the least-privilege app role (E11.S1, TBX-05).

``test_demo_checklist_follows_a_builder_and_a_participant`` walks a team from registration to
its first deploy: at each stage the builder and the participant get the right items, the right
status and the right next step. The intake and the Creator sign-in go through their real APIs;
what GitHub, the orchestrator and the deploy workflow would write is written here as SQL (each
of those is tested end to end by its own story). The browser version is
``frontend/e2e/readiness-demo.spec.ts``.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from pathcreators import outbox
from pathcreators.app import create_app
from pathcreators.db.settings import DatabaseSettings
from pathcreators.integrations.github import InMemoryGitHubClient
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_device_flow import Clock, sign_in_creator
from tests.db.test_team_approval import manager_of
from tests.db.test_teams_api import (
    DANIEL,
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
)

__all__ = ["people"]

PEPPER = secrets.token_urlsafe(32)  # generated per run, never a fixed value
STRANGER = "stranger@example.org"


@pytest.fixture
async def auth(
    migrated_database_url: str, app_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", PEPPER)
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    app = create_app(database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)))
    async with auth_harness(migrated_database_url, monkeypatch, app=app) as harness:
        yield harness
    await outbox.stop_scheduled_retry()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    from pathcreators.security.device import router as device_router

    c = Clock()
    monkeypatch.setattr(device_router, "utcnow", c)
    return c


# --- helpers -------------------------------------------------------------------------------


async def team(auth: AuthHarness, people: People) -> tuple[str, str]:
    """Lena leads, Daniel builds, Maya takes part. The event starts in a month."""
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id: str = (await register(leader, event_id))["id"]
    link = await join_link(leader, team_id)
    for email in (DANIEL, MAYA):
        assert (await accept(await people(email), link)).status_code == 200
    daniel = await people(DANIEL)
    me = (await ok(daniel, "GET", f"/api/teams/{team_id}"))["my_user_id"]
    await ok(daniel, "PATCH", f"/api/teams/{team_id}/members/{me}", {"is_builder": True})
    return event_id, team_id


async def readiness(client: AuthHarness, team_id: str) -> dict[str, Any]:
    response = await send(client, "GET", f"/api/team-readiness/teams/{team_id}")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    return body


def items(body: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return {i["key"]: (i["status"], i["reason"]) for i in body["items"]}


async def sql(auth: AuthHarness, statement: str, **params: Any) -> None:
    async with (await _db(auth)).session() as db:
        await db.execute(text(statement), params)
        await db.commit()


async def set_environment(auth: AuthHarness, team_id: str, state: str, **extra: Any) -> None:
    """What the orchestrator would write: the team's environment in ``state``."""
    tid = uuid.UUID(team_id)
    async with (await _db(auth)).session() as db:
        found = await db.scalar(
            text("SELECT count(*) FROM team_environments WHERE team_id = :t"), {"t": tid}
        )
        if not found:
            short = tid.hex[:12]
            await db.execute(
                text(
                    "INSERT INTO team_environments (id, team_id, event_id, state, namespace,"
                    " database_name, database_size_state) SELECT gen_random_uuid(), id,"
                    " event_id, :s, :ns, :dbn, 'unknown' FROM teams WHERE id = :t"
                ),
                {"t": tid, "s": state, "ns": f"team-{short}", "dbn": f"team_{short}"},
            )
        sets = ", ".join(["state = :s", *(f"{k} = :{k}" for k in extra)])
        await db.execute(
            text(f"UPDATE team_environments SET {sets} WHERE team_id = :t"),  # noqa: S608 - test
            {"t": tid, "s": state, **extra},
        )
        await db.commit()


async def create_repository(auth: AuthHarness, team_id: str) -> None:
    """What the repository part would write once GitHub made the repository."""
    await sql(
        auth,
        "INSERT INTO team_repositories (id, team_id, event_id, name, github_id, full_name,"
        " html_url, requested_at, created_on_github_at) SELECT gen_random_uuid(), id, event_id,"
        " 'lamplight', 777, 'faithtech/lamplight', 'https://github.com/faithtech/lamplight',"
        " now(), now() FROM teams WHERE id = :t",
        t=uuid.UUID(team_id),
    )
    await set_environment(auth, team_id, "ready", repo_url="https://github.com/faithtech/lamplight")


async def set_invitation(auth: AuthHarness, team_id: str, status: str) -> None:
    """What the membership sync and GitHub's webhooks would write for Daniel's verified
    account."""
    await sql(
        auth,
        "INSERT INTO team_repo_collaborators (id, repository_id, user_id, github_user_id,"
        " github_login, status, invited_at, auto_invite, resend_count, attempts)"
        " SELECT gen_random_uuid(), r.id, m.user_id, i.github_user_id, i.github_username, :s,"
        " now(), true, 0, 0 FROM team_repositories r"
        " JOIN memberships m ON m.team_id = r.team_id"
        " JOIN users u ON u.id = m.user_id"
        " JOIN intakes i ON i.membership_id = m.id"
        " WHERE r.team_id = :t AND u.email = :e"
        " ON CONFLICT (repository_id, github_user_id) DO UPDATE SET status = :s",
        t=uuid.UUID(team_id),
        s=status,
        e=DANIEL,
    )


async def deploy(auth: AuthHarness, team_id: str, status: str, run_id: int) -> None:
    """What the deploy workflow's status callback would write."""
    await sql(
        auth,
        "INSERT INTO deployments (id, team_id, event_id, repository_github_id, commit_sha, run_id,"
        " run_attempt, status, started_at, log_url) SELECT gen_random_uuid(), id, event_id, 777,"
        " :sha, :run, 1, :s, :at, 'https://github.com/faithtech/lamplight/actions/runs/1'"
        " FROM teams WHERE id = :t",
        t=uuid.UUID(team_id),
        sha=f"{run_id:040x}",
        run=run_id,
        s=status,
        at=datetime.now(UTC) - timedelta(seconds=30) + timedelta(seconds=run_id),
    )


# --- the demo ------------------------------------------------------------------------------


async def test_demo_checklist_follows_a_builder_and_a_participant(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await team(auth, people)
    daniel, maya, lena = await people(DANIEL), await people(MAYA), await people(LEADER)
    auth.app.state.github = InMemoryGitHubClient(["daniel-pcdemo-x9"])

    # A brand-new builder: start with the intake; everything else waits for approval.
    fresh = await readiness(daniel, team_id)
    assert (fresh["role"], fresh["is_leader"], fresh["environment"]) == (
        "builder",
        False,
        "not_approved",
    )
    assert items(fresh) == {
        "intake": ("todo", "not_started"),
        "github": ("todo", "missing"),
        "repository": ("waiting", "not_approved"),
        "invite": ("waiting", "no_repository"),
        "creator": ("waiting", "not_approved"),
        "deploy": ("waiting", "not_approved"),
    }
    assert [i["key"] for i in fresh["items"]] == [
        "intake",
        "github",
        "repository",
        "invite",
        "creator",
        "deploy",
    ]
    assert (fresh["next_step"], fresh["done"], fresh["total"]) == ("intake", 0, 6)

    # A participant never sees the builder-only items.
    participant = await readiness(maya, team_id)
    assert participant["role"] == "participant"
    assert items(participant) == {
        "intake": ("todo", "not_started"),
        "repository": ("waiting", "not_approved"),
        "deploy": ("waiting", "not_approved"),
    }

    # Daniel starts the intake, then finishes it with a GitHub username GitHub confirms.
    me_url = f"/api/intake/teams/{team_id}/me"
    await ok(daniel, "PATCH", me_url, {"skill_level": "some_experience"})
    assert items(await readiness(daniel, team_id))["intake"] == ("todo", "in_progress")
    await ok(daniel, "PATCH", me_url, {"roles": ["back_end"], "device_os": "macos-13-plus"})
    await ok(daniel, "PATCH", me_url, {"github_username": "daniel-pcdemo-x9"})
    after_intake = await readiness(daniel, team_id)
    assert items(after_intake)["intake"] == ("done", "complete")
    assert items(after_intake)["github"] == ("done", "verified")
    assert after_intake["next_step"] is None, "nothing to do until the team is approved"

    # Maya's intake: two answers.
    await ok(maya, "PATCH", me_url, {"skill_level": "never_built", "roles": ["design"]})
    assert items(await readiness(maya, team_id))["intake"] == ("done", "complete")

    # Approved: Creator sign-in opens up; the hosting space is queued.
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    approved = await readiness(daniel, team_id)
    assert approved["environment"] in ("waiting", "setting_up")
    assert items(approved)["creator"] == ("todo", "not_signed_in")
    assert items(approved)["repository"] == ("waiting", "waiting_for_environment")
    assert approved["next_step"] == "creator"

    # Daniel signs Creator in from his terminal.
    async with auth.from_ip("192.0.2.30") as terminal:
        await sign_in_creator(terminal.client, daniel, team_id, clock)
    signed_in = await readiness(daniel, team_id)
    assert items(signed_in)["creator"] == ("done", "signed_in")
    assert signed_in["next_step"] is None

    # The hosting space is ready: the leader creates the repository, everyone else waits.
    await set_environment(auth, team_id, "awaiting_repo", app_url="https://lamplight.apps.test")
    assert (await readiness(daniel, team_id))["environment"] == "ready"
    assert items(await readiness(daniel, team_id))["repository"] == ("waiting", "can_create")
    leader_view = await readiness(lena, team_id)
    assert leader_view["is_leader"] is True
    assert items(leader_view)["repository"] == ("todo", "can_create")
    assert leader_view["next_step"] == "intake", "Lena hasn't done her intake yet"

    # The repository exists and GitHub invited Daniel: accept it.
    await create_repository(auth, team_id)
    await set_invitation(auth, team_id, "pending")
    invited = await readiness(daniel, team_id)
    assert items(invited)["repository"] == ("done", "ready")
    assert items(invited)["invite"] == ("todo", "pending")
    assert items(invited)["deploy"] == ("todo", "never_deployed")
    assert invited["next_step"] == "invite"
    assert items(await readiness(maya, team_id))["deploy"] == ("waiting", "never_deployed")

    await set_invitation(auth, team_id, "accepted")
    accepted = await readiness(daniel, team_id)
    assert items(accepted)["invite"] == ("done", "accepted")
    assert accepted["next_step"] == "deploy"

    # The first push: deploying, then a failure Daniel can fix, then live.
    await deploy(auth, team_id, "in_progress", 1)
    assert items(await readiness(daniel, team_id))["deploy"] == ("waiting", "deploying")
    await sql(auth, "UPDATE deployments SET status = 'failed' WHERE run_id = 1")
    assert items(await readiness(daniel, team_id))["deploy"] == ("problem", "failed")
    assert items(await readiness(maya, team_id))["deploy"] == ("waiting", "failed")
    await deploy(auth, team_id, "succeeded", 2)
    live = await readiness(daniel, team_id)
    assert items(live)["deploy"] == ("done", "live")
    assert (live["next_step"], live["done"], live["total"]) == (None, 6, 6)

    # A later failed deploy doesn't undo the first one.
    await deploy(auth, team_id, "failed", 3)
    assert items(await readiness(daniel, team_id))["deploy"] == ("done", "live")
    maya_done = await readiness(maya, team_id)
    assert (maya_done["done"], maya_done["total"]) == (3, 3)


async def test_after_the_event_the_checklist_says_it_ended(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team(auth, people)
    daniel = await people(DANIEL)
    before = await readiness(daniel, team_id)
    assert before["next_step"] == "intake"
    await sql(
        auth,
        "UPDATE events SET starts_at = now() - interval '7 hours',"
        " window_opens_at = now() - interval '7 hours',"
        " build_starts_at = now() - interval '6 hours',"
        " window_closes_at = now() - interval '2 hours',"
        " ends_at = now() - interval '1 hour' WHERE id = :e",
        e=uuid.UUID(event_id),
    )
    after = await readiness(daniel, team_id)
    assert after["environment"] == "closed"
    assert after["next_step"] is None
    assert {i["status"] for i in after["items"]} == {"waiting"}
    assert {i["reason"] for i in after["items"]} == {"event_ended"}


async def test_no_new_invitations_left_means_asking_the_leader(
    auth: AuthHarness, people: People
) -> None:
    event_id, team_id = await team(auth, people)
    daniel = await people(DANIEL)
    auth.app.state.github = InMemoryGitHubClient(["daniel-pcdemo-x9"])
    await ok(
        daniel, "PATCH", f"/api/intake/teams/{team_id}/me", {"github_username": "daniel-pcdemo-x9"}
    )
    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    await create_repository(auth, team_id)
    await set_invitation(auth, team_id, "expired")
    assert items(await readiness(daniel, team_id))["invite"] == ("todo", "expired")
    await sql(
        auth,
        "UPDATE team_repo_collaborators SET resend_count = 99, resend_window_started_at = now()",
    )
    assert items(await readiness(daniel, team_id))["invite"] == ("todo", "resend_limit")


# --- edges ---------------------------------------------------------------------------------


async def test_only_members_get_a_checklist(auth: AuthHarness, people: People) -> None:
    event_id, team_id = await team(auth, people)
    stranger = await people(STRANGER)
    problem(await send(stranger, "GET", f"/api/team-readiness/teams/{team_id}"), 404, "not_found")
    # An event manager can look at the team, but it isn't their checklist.
    sam = await manager_of(auth, people, event_id)
    problem(await send(sam, "GET", f"/api/team-readiness/teams/{team_id}"), 404, "not_found")
    missing = f"/api/team-readiness/teams/{uuid.uuid4()}"
    problem(await send(sam, "GET", missing), 404, "not_found")
    async with auth.from_ip("192.0.2.40") as anonymous:
        response = await anonymous.client.get(f"/api/team-readiness/teams/{team_id}")
        assert response.status_code == 401


async def test_unverified_and_revoked_states(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, team_id = await team(auth, people)
    daniel = await people(DANIEL)
    # GitHub can't be reached: the username is saved, unverified, and needs another look.
    github = InMemoryGitHubClient(["dan-pcdemo-x9"])
    github.outage = "unreachable"
    auth.app.state.github = github
    await ok(
        daniel, "PATCH", f"/api/intake/teams/{team_id}/me", {"github_username": "dan-pcdemo-x9"}
    )
    assert items(await readiness(daniel, team_id))["github"] == ("todo", "unverified")

    sam = await manager_of(auth, people, event_id)
    await ok(sam, "POST", f"/api/teams/{team_id}/approve", {})
    async with auth.from_ip("192.0.2.31") as terminal:
        await sign_in_creator(terminal.client, daniel, team_id, clock)
    assert items(await readiness(daniel, team_id))["creator"] == ("done", "signed_in")
    # `creator logout` (or any revocation) means signing in again.
    await sql(
        auth,
        "UPDATE builder_tokens SET revoked_at = now(), revoked_reason = 'signed_out'",
    )
    assert items(await readiness(daniel, team_id))["creator"] == ("todo", "not_signed_in")

    # The repository exists but Daniel's username isn't verified: the invitation waits on it.
    await create_repository(auth, team_id)
    assert items(await readiness(daniel, team_id))["invite"] == ("waiting", "needs_github")
    # The repository part failed: the leader can try again; Daniel waits.
    await sql(auth, "DELETE FROM team_repositories")
    await set_environment(auth, team_id, "failed")
    async with (await _db(auth)).session() as db:
        env_id = await db.scalar(
            text("SELECT id FROM team_environments WHERE team_id = :t"),
            {"t": uuid.UUID(team_id)},
        )
        await db.execute(
            text(
                "INSERT INTO team_environment_parts (id, environment_id, part, state, attempts,"
                " details) VALUES (gen_random_uuid(), :e, 'repository', 'failed', 3, '{}')"
                " ON CONFLICT (environment_id, part) DO UPDATE SET state = 'failed'"
            ),
            {"e": env_id},
        )
        await db.commit()
    failed = await readiness(daniel, team_id)
    assert failed["environment"] == "problem"
    assert items(failed)["repository"] == ("waiting", "failed")
    assert items(await readiness(await people(LEADER), team_id))["repository"] == (
        "problem",
        "failed",
    )
