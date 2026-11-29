"""E12.S2 on a real database: the console's own action APIs (AI quota, the audit log viewer)
and the story demo, done over HTTP as the console does it.

The demo is ``test_demo_lift_a_quota_and_suspend_a_builder_then_find_both_in_the_audit_log``.
Creating a repository on the team's behalf runs against the fake GitHub in
``test_console_repository.py``; the browser demo is
``frontend/e2e/console-actions-demo.spec.ts``.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pathcreators.domain.users.roles import Role
from pathcreators.gateway.quota.provision import ensure_team_quota
from pathcreators.privacy.erasure import DELETED_EMAIL, DELETED_NAME
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db.test_event_window_access import _as, _post, _seed_open_event

MANAGER = "sam@example.org"
OTHER_MANAGER = "olu@example.org"
EVERY_EVENT = "eve@example.org"
ADMIN = "ada@example.org"
OUTSIDER = "pat@example.org"
QUOTA = "/api/console-actions/teams/{team}/quota"
AUDIT = "/api/console-actions/audit"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        yield harness


@pytest.fixture
async def owner(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(migrated_database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _event_with_quota(owner: async_sessionmaker[AsyncSession]) -> dict[str, uuid.UUID]:
    """An open event with one approved team (Lina leads, Maya builds) that has its AI quota."""
    async with owner() as db:
        ids = await _seed_open_event(db)
        assert await ensure_team_quota(db, ids["team"]) is not None
        await db.commit()
    return ids


async def _put(auth: AuthHarness, url: str, body: dict[str, Any]) -> Response:
    return await auth.client.put(url, json=body, headers={"X-CSRF-Token": auth.csrf})


async def _audit(auth: AuthHarness, **params: Any) -> dict[str, Any]:
    response = await auth.client.get(
        AUDIT, params={k: str(v) for k, v in params.items() if v is not None}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    return body


async def _user_id(auth: AuthHarness) -> str:
    me = (await auth.client.get("/api/auth/session")).json()
    return str(me["user"]["id"])


# --- the demo ---------------------------------------------------------------------------------


async def test_demo_lift_a_quota_and_suspend_a_builder_then_find_both_in_the_audit_log(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    ids = await _event_with_quota(owner)
    event, team, maya = ids["event"], ids["team"], ids["maya"]
    await _as(auth, MANAGER, Role.EVENT_MANAGER, event)
    started = datetime.now(UTC)

    # The console reads the quota, then lifts the budget and the token limit.
    before = await auth.client.get(QUOTA.format(team=team))
    assert before.status_code == 200, before.text
    assert before.json()["set_up"] is True
    assert before.json()["source"] == "event_defaults"
    # E13.S3: never above the spend cap minus the team's fixed costs.
    most = before.json()["max_budget_usd"]
    assert 0 < most < before.json()["spend_cap_usd"]
    over = await _put(auth, QUOTA.format(team=team), {"budget_usd": str(most + 1)})
    assert over.status_code == 422
    assert over.json()["detail"]["code"] == "budget_over_cap"
    assert f"${most:,.2f}" in over.json()["detail"]["fields"]["budget_usd"]
    lifted = await _put(
        auth,
        QUOTA.format(team=team),
        {"budget_usd": "40", "token_limit": 5000, "reason": "Demo needs more room"},
    )
    assert lifted.status_code == 200, lifted.text
    assert lifted.json()["changed"] is True
    quota = lifted.json()["quota"]
    assert quota["budget_usd"] == 40
    assert lifted.json()["warnings"] == []
    assert quota["token_limit"] == 5000
    assert quota["source"] == "manual"
    assert quota["spend_cap_usd"] == 50

    # ... and suspends Maya with the existing access API.
    suspended = await _post(
        auth,
        f"/api/events/{event}/teams/{team}/members/{maya}/suspend",
        {"reason": "Sharing her token"},
    )
    assert suspended.status_code == 200, suspended.text

    # Both are in the console's audit log, newest first, by the manager, with names.
    page = await _audit(auth, event_id=event)
    actions = [e["action"] for e in page["entries"]]
    assert actions[:2] == ["builder.ai_suspended", "quota.changed"]
    suspension, change = page["entries"][0], page["entries"][1]
    me = await _user_id(auth)
    for entry in (suspension, change):
        assert entry["actor"] == {
            "key": f"user:{me}",
            "type": "user",
            "user_id": me,
            "name": entry["actor"]["name"],
            "deleted": False,
        }
        assert entry["team_name"] == "Lamplight"
        assert entry["event_name"] == "Build Night Beirut"
    assert suspension["target_type"] == "user"
    assert suspension["target_name"] == "Maya"
    assert suspension["details"] == {"reason_given": True}  # the reason itself is never audited
    assert change["details"]["after"] == {"budget_usd": 40, "tokens": 5000}
    assert change["details"]["before"]["tokens"] == 1000
    assert change["details"]["reason"] == "Demo needs more room"

    # Each filter finds them: team, actor, action, time range.
    by_team = await _audit(auth, team_id=team)
    assert {e["action"] for e in by_team["entries"]} >= {"builder.ai_suspended", "quota.changed"}
    by_actor = await _audit(auth, actor=f"user:{me}", event_id=event)
    assert [e["action"] for e in by_actor["entries"]] == ["builder.ai_suspended", "quota.changed"]
    only_quota = await _audit(auth, event_id=event, action="quota.changed")
    assert [e["seq"] for e in only_quota["entries"]] == [change["seq"]]
    window = await _audit(
        auth,
        team_id=team,
        since=started.isoformat(),
        until=(datetime.now(UTC) + timedelta(seconds=5)).isoformat(),
    )
    assert len(window["entries"]) == 2
    future = await _audit(auth, event_id=event, since=(datetime.now(UTC) + timedelta(hours=1)))
    assert future["entries"] == []

    # The filter lists offer who acted and what happened in the event.
    facets = (await auth.client.get(f"{AUDIT}/facets", params={"event_id": str(event)})).json()
    assert f"user:{me}" in [a["key"] for a in facets["actors"]]
    assert {"builder.ai_suspended", "quota.changed"} <= set(facets["actions"])


# --- AI quota ---------------------------------------------------------------------------------


async def test_quota_changes_are_checked_and_only_real_changes_are_audited(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    ids = await _event_with_quota(owner)
    await _as(auth, MANAGER, Role.EVENT_MANAGER, ids["event"])
    url = QUOTA.format(team=ids["team"])

    refused = await _put(
        auth, url, {"budget_usd": "-1", "rate_per_minute": 0, "token_limit": -5, "burst": 10**9}
    )
    assert refused.status_code == 422
    detail = refused.json()["detail"]
    assert detail["code"] == "invalid_quota"
    assert set(detail["fields"]) == {"budget_usd", "rate_per_minute", "token_limit", "burst"}
    assert detail["fields"]["budget_usd"] == "The budget can't be negative."

    nothing = await _put(auth, url, {"reason": "just looking"})
    assert nothing.status_code == 422
    assert nothing.json()["detail"]["code"] == "nothing_to_change"

    current = (await auth.client.get(url)).json()
    same = await _put(auth, url, {"token_limit": current["token_limit"]})
    assert same.status_code == 200
    assert same.json()["changed"] is False
    assert (await _audit(auth, team_id=ids["team"]))["entries"] == []

    raised = await _put(auth, url, {"max_concurrent": 9, "rate_per_minute": 77, "burst": 31})
    assert raised.json()["changed"] is True
    [entry] = (await _audit(auth, team_id=ids["team"]))["entries"]
    assert entry["details"]["after"] == {"max_concurrent": 9, "rate_per_minute": 77, "burst": 31}
    assert "reason" not in entry["details"]
    async with owner() as db:
        row = (
            await db.execute(
                text("SELECT max_concurrent, source FROM team_quotas WHERE team_id = :t"),
                {"t": ids["team"]},
            )
        ).one()
    assert tuple(row) == (9, "manual")

    # A limit at or below what the team has used is allowed, with a warning: its AI pauses.
    async with owner() as db:
        await db.execute(
            text("UPDATE team_quotas SET used_tokens = 800 WHERE team_id = :t"),
            {"t": ids["team"]},
        )
        await db.commit()
    lowered = await _put(auth, url, {"token_limit": 500})
    assert lowered.status_code == 200
    assert lowered.json()["warnings"] == [
        "The token limit is at or below what the team has already used (800), so its AI pauses now."
    ]


async def test_quota_before_approval_and_for_people_who_may_not(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)  # approved, but its quota isn't created yet
        other = await _seed_open_event(db)
    url = QUOTA.format(team=ids["team"])

    await _as(auth, OTHER_MANAGER, Role.EVENT_MANAGER, other["event"])
    assert (await auth.client.get(url)).status_code == 404
    hidden = await _put(auth, url, {"token_limit": 1})
    assert hidden.status_code == 404
    assert hidden.json()["detail"]["code"] == "not_found"

    await _as(auth, ADMIN, Role.ADMIN, None)
    view = (await auth.client.get(url)).json()
    assert view["set_up"] is False
    assert view["source"] is None
    no_quota = await _put(auth, url, {"token_limit": 1})
    assert no_quota.status_code == 409
    assert no_quota.json()["detail"]["code"] == "no_quota"
    unknown = await _put(auth, QUOTA.format(team=uuid.uuid4()), {"token_limit": 1})
    assert unknown.status_code == 404


# --- the audit log viewer: who sees what --------------------------------------------------------


async def _entry(
    owner: async_sessionmaker[AsyncSession],
    *,
    action: str,
    event_id: uuid.UUID | None,
    team_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    actor_name: str | None = None,
    details: str = "{}",
    target: tuple[str, uuid.UUID] | None = None,
) -> None:
    async with owner() as db:
        await db.execute(
            text(
                "INSERT INTO audit_events (id, actor_type, actor_user_id, actor_name, action,"
                " target_type, target_id, event_id, team_id, details) VALUES (:id, :type, :uid,"
                " :name, :action, :target_type, :target, :event, :team, CAST(:details AS jsonb))"
            ),
            {
                "id": uuid.uuid4(),
                "type": "user" if actor_user_id else "system",
                "uid": actor_user_id,
                "name": actor_name,
                "action": action,
                "team": team_id,
                "target_type": target[0] if target else "team",
                "target": str(target[1]) if target else None if team_id is None else str(team_id),
                "event": event_id,
                "details": details,
            },
        )
        await db.commit()


async def test_managers_see_only_their_events_and_admins_see_everything(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    tag = uuid.uuid4().hex[:8]
    async with owner() as db:
        mine = await _seed_open_event(db)
        theirs = await _seed_open_event(db)
    for event, label in ((mine["event"], "mine"), (theirs["event"], "theirs"), (None, "platform")):
        await _entry(owner, action=f"console_test.{label}_{tag}", event_id=event, actor_name="cli")

    await _as(auth, MANAGER, Role.EVENT_MANAGER, mine["event"])
    seen = [e["action"] for e in (await _audit(auth))["entries"]]
    assert f"console_test.mine_{tag}" in seen
    assert f"console_test.theirs_{tag}" not in seen
    assert f"console_test.platform_{tag}" not in seen
    refused = await auth.client.get(AUDIT, params={"event_id": str(theirs["event"])})
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "forbidden"
    assert (
        await auth.client.get(f"{AUDIT}/facets", params={"event_id": str(theirs["event"])})
    ).status_code == 403
    # A team of another event filters to nothing: the scope still applies.
    assert (await _audit(auth, team_id=theirs["team"]))["entries"] == []

    await _as(auth, EVERY_EVENT, Role.EVENT_MANAGER, None)
    assert (await auth.client.get(f"{AUDIT}/facets")).json()["scope"] == "every_event"
    platform = await _audit(auth, action=f"console_test.platform_{tag}")
    assert platform["entries"] == []  # managers see events' entries, not platform-wide ones
    assert (await _audit(auth, action=f"console_test.theirs_{tag}"))["entries"]

    await _as(auth, ADMIN, Role.ADMIN, None)
    assert (await auth.client.get(f"{AUDIT}/facets")).json()["scope"] == "everything"
    [entry] = (await _audit(auth, action=f"console_test.platform_{tag}"))["entries"]
    assert entry["event_id"] is None
    assert entry["actor"] == {
        "key": "system:cli",
        "type": "system",
        "user_id": None,
        "name": "cli",
        "deleted": False,
    }
    by_system = await _audit(auth, actor="system:cli", action=f"console_test.mine_{tag}")
    assert len(by_system["entries"]) == 1

    await _as(auth, OUTSIDER, None, None)
    nobody = await auth.client.get(AUDIT)
    assert nobody.status_code == 403
    assert (await auth.client.get(f"{AUDIT}/facets")).status_code == 403


async def test_deleted_accounts_read_deleted_account_and_pages_continue(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession]
) -> None:
    async with owner() as db:
        ids = await _seed_open_event(db)
        placeholder = uuid.uuid4()
        await db.execute(
            text(
                "INSERT INTO users (id, email, display_name, disabled_at)"
                " VALUES (:id, :email, :name, now())"
            ),
            {"id": placeholder, "email": DELETED_EMAIL, "name": DELETED_NAME},
        )
        await db.commit()
    event, team = ids["event"], ids["team"]
    gone = uuid.uuid4()  # an actor whose row no longer exists at all
    await _entry(owner, action="team.member_left", event_id=event, team_id=team,
                 actor_user_id=placeholder)  # fmt: skip
    await _entry(owner, action="team.member_left", event_id=event, team_id=team,
                 actor_user_id=gone)  # fmt: skip
    for _ in range(3):
        await _entry(owner, action="team.member_updated", event_id=event, team_id=team,
                     actor_user_id=ids["lina"], details='{"is_builder": true}')  # fmt: skip

    await _entry(owner, action="team.member_removed", event_id=event, team_id=team,
                 actor_user_id=ids["lina"], target=("user", gone),
                 details=f'{{"user_id": "{ids["maya"]}", "removed_user_ids": ["{gone}"],'
                 f' "github_user_id": 12}}')  # fmt: skip

    await _as(auth, MANAGER, Role.EVENT_MANAGER, event)
    [removed] = (await _audit(auth, event_id=event, action="team.member_removed"))["entries"]
    assert removed["target_name"] == "Deleted account"
    assert removed["target_deleted"] is True
    assert removed["people"] == {
        str(ids["maya"]): {"name": "Maya", "deleted": False},
        str(gone): {"name": "Deleted account", "deleted": True},
    }
    left = (await _audit(auth, event_id=event, action="team.member_left"))["entries"]
    assert [(e["actor"]["name"], e["actor"]["deleted"]) for e in left] == [
        ("Deleted account", True),
        ("Deleted account", True),
    ]
    facets = (await auth.client.get(f"{AUDIT}/facets", params={"event_id": str(event)})).json()
    people = [a["name"] for a in facets["actors"] if a["type"] == "user"]
    assert people == ["Lina", "Deleted account", "Deleted account"]
    assert {"team.member_left", "team.member_updated"} <= set(facets["actions"])
    assert facets["scope"] == "some_events"

    first = await _audit(auth, team_id=team, limit=2)
    assert len(first["entries"]) == 2
    assert first["entries"][0]["actor"]["name"] == "Lina"
    second = await _audit(auth, team_id=team, limit=2, before=first["next_before"])
    third = await _audit(auth, team_id=team, limit=2, before=second["next_before"])
    seqs = [e["seq"] for page in (first, second, third) for e in page["entries"]]
    assert seqs == sorted(seqs, reverse=True)
    assert len(seqs) == 6
    last = await _audit(auth, team_id=team, limit=2, before=third["next_before"])
    assert last == {"entries": [], "next_before": None}

    bad = await auth.client.get(AUDIT, params={"actor": "someone"})
    assert bad.status_code == 422
    assert bad.json()["detail"]["fields"] == {"actor": "Pick someone from the list."}
    backwards = await auth.client.get(
        AUDIT,
        params={"since": datetime.now(UTC).isoformat(), "until": "2020-01-01T00:00:00+00:00"},
    )
    assert backwards.status_code == 422
    assert backwards.json()["detail"]["code"] == "invalid_filter"


async def test_the_admin_command_makes_the_same_audited_change(
    auth: AuthHarness, owner: async_sessionmaker[AsyncSession], migrated_database_url: str
) -> None:
    """``python -m pathcreators.gateway.quota set`` and the console share ``set_team_quota``:
    same bounds, same ``quota.changed`` shape (keys that survive the audit's redaction)."""
    ids = await _event_with_quota(owner)
    team = str(ids["team"])

    async def cli(*args: str) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "pathcreators.gateway.quota", *args,
            env={**os.environ, "PATHCREATORS_DATABASE_URL": migrated_database_url},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )  # fmt: skip
        out, _ = await proc.communicate()
        return proc.returncode or 0, out.decode()

    code, out = await cli("set", team, "--tokens", "-1")
    assert code == 2, out
    assert "token_limit: The token limit can't be negative." in out
    code, out = await cli("set", team, "--tokens", "7000", "--budget-usd", "12.5", "--reason", "x")
    assert code == 0, out

    await _as(auth, MANAGER, Role.EVENT_MANAGER, ids["event"])
    [entry] = (await _audit(auth, team_id=ids["team"]))["entries"]
    assert entry["actor"]["key"] == "system:cli"
    assert entry["details"]["after"] == {"budget_usd": 12.5, "tokens": 7000}
    assert entry["details"]["before"]["tokens"] == 1000
    assert entry["details"]["reason"] == "x"
