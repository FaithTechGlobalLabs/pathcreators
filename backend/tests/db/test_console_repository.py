"""E12.S2: a manager creates a team's repository on its behalf from the console (OPS-02),
against the fake GitHub and the in-memory Kubernetes API of the E07.S2 tests (``World``).

The same rules as the leader's button apply (name, stage, once only), the worker creates it
the same way, and the audit log says the manager asked, on the team's behalf.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text

from pathcreators.team_repos import service
from tests.db._auth_support import AuthHarness
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    LEADER,
    MAYA,
    SAM,
    STRANGER,
    auth,
    people,
)
from tests.db.test_team_repository import (  # noqa: F401 - pytest fixtures
    TEMPLATE,
    World,
    _no_local_orchestrator,
    gh,
    make_world,
    quiet_outbox,
)
from tests.db.test_teams_api import People, _db, ok, problem, send
from tests.fakes.github import FakeGitHub


@pytest.fixture
async def world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[World]:
    async for w in make_world(auth, people, gh, monkeypatch):
        yield w


def url(w: World) -> str:
    return f"/api/console-actions/teams/{w.team_id}/repository"


async def test_a_manager_creates_the_repository_on_the_teams_behalf(world: World) -> None:
    w = world
    manager = await w.as_(SAM)
    view = await w.overview(SAM)
    assert view["stage"] == "can_create"
    assert view["can_create"] is False  # the team page's button stays the leader's

    created = await send(manager, "POST", url(w), {"name": view["suggested_name"]})
    assert created.status_code == 200, created.text
    assert created.json()["stage"] == "creating"
    assert (await w.env()).state == "creating_repo"
    problem(await send(manager, "POST", url(w), {"name": "again"}), 409, "already_requested")

    await w.run_job()  # the worker creates it exactly as for the leader
    assert (await w.env()).state == "ready"
    row = await w.repo_row()
    assert row.full_name == f"{w.gh.org}/{view['suggested_name']}"

    async with (await _db(w.auth)).session() as db:
        entries = (
            await db.execute(
                text(
                    "SELECT a.details, u.email FROM audit_events a JOIN users u"
                    " ON u.id = a.actor_user_id WHERE a.team_id = :t"
                    " AND a.action = 'team_repository.requested'"
                ),
                {"t": uuid.UUID(w.team_id)},
            )
        ).all()
    assert [(e.details, e.email) for e in entries] == [
        ({"name": view["suggested_name"], "on_behalf": True}, SAM)
    ]


async def test_only_managers_and_the_same_rules_as_the_leader(world: World) -> None:
    w = world
    for email in (STRANGER, MAYA, LEADER):  # members and the leader use the team page instead
        response = await send(await w.as_(email), "POST", url(w), {"name": "lamplight-repo"})
        problem(response, 404, "not_found")
    manager = await w.as_(SAM)
    problem(await send(manager, "POST", url(w), {"name": "No Spaces"}), 422, "invalid_name")
    problem(await send(manager, "POST", url(w), {"name": TEMPLATE}), 422, "invalid_name")
    other = f"/api/console-actions/teams/{uuid.uuid4()}/repository"
    problem(await send(manager, "POST", other, {"name": "x-repo"}), 404, "not_found")
    assert (await w.env()).state == "awaiting_repo"
    assert (await ok(manager, "POST", url(w), {"name": "lamplight-repo"}))["stage"] == "creating"


async def test_two_people_asking_at_once_is_already_requested_not_name_taken(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The leader and a manager click at the same moment: the second insert hits the team's
    unique row, which is "already asked for", not another team's name."""
    w = world
    async with (await _db(w.auth)).session() as db:
        event_id = (
            await db.execute(text("SELECT event_id FROM teams WHERE id = :t"), {"t": w.team_id})
        ).scalar_one()
        await db.execute(
            text(
                "INSERT INTO team_repositories (team_id, event_id, name, requested_at)"
                " VALUES (:t, :e, 'leader-got-there-first', now())"
            ),
            {"t": uuid.UUID(w.team_id), "e": event_id},
        )
        await db.commit()
    real = getattr(service, "repository_of")  # noqa: B009 - imported there, patched here
    calls = {"n": 0}

    async def first_look_misses(db: Any, team_id: uuid.UUID) -> Any:
        calls["n"] += 1
        return None if calls["n"] == 1 else await real(db, team_id)

    monkeypatch.setattr(service, "repository_of", first_look_misses)
    manager = await w.as_(SAM)
    message = problem(
        await send(manager, "POST", url(w), {"name": "lamplight-repo"}), 409, "already_requested"
    )
    assert message == "Lamplight's repository has already been asked for."
