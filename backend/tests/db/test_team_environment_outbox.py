"""T6's trigger, end to end through the outbox (E05.S4): a manager approves a team, the
``team.approved`` event reaches ``orchestrator/subscribers.py``, and the team gets its
environment; the leader withdraws, ``team.withdrawn`` arrives, and the environment is removed.
A rejection after approval removes it too. The parts are scripted; the cluster version of the
same flow is in ``tests/db/k8s``."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.orchestrator.framework import service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.outbox.models import OutboxDelivery, OutboxEvent
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted
from tests.db.test_teams_api import People, _db, auth, make_event, ok, people, register

__all__ = ["auth", "people"]

MANAGER = "sam.manager@example.org"
LEADER = "lena.leader@example.org"


@pytest.fixture(autouse=True)
async def quiet_outbox(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    monkeypatch.setenv("PATHCREATORS_OUTBOX_DRAIN_ON_STARTUP", "false")
    get_settings.cache_clear()
    yield
    await outbox.stop_scheduled_retry()


@pytest.fixture(autouse=True)
def _no_local_orchestrator() -> Iterator[None]:
    yield
    service.set_local_orchestrator(None)


async def environment(auth: AuthHarness, team_id: str) -> TeamEnvironment | None:
    async with (await _db(auth)).session() as db:
        return (
            await db.scalars(
                select(TeamEnvironment).where(TeamEnvironment.team_id == uuid.UUID(team_id))
            )
        ).one_or_none()


async def setup(auth: AuthHarness, people: People) -> tuple[Orchestrator, Scripted, str, str]:
    database = await _db(auth)
    parts = [
        Scripted("namespace"),
        Scripted("database", ("namespace",)),
        Scripted("web_address", ("namespace",)),  # E07.S4; every registered part has a row
    ]
    orch = Orchestrator(database, RecordingRunner(), parts, OrchestratorSettings(), clock=Clock())
    orch.install()
    event_id = await make_event(auth)
    leader = await people(LEADER)
    team_id = (await register(leader, event_id))["id"]
    manager = await people(MANAGER)
    async with database.session() as db:
        user = await find_user_by_email(db, MANAGER)
        assert user is not None
        await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=uuid.UUID(event_id))
        await db.commit()
    await ok(manager, "POST", f"/api/teams/{team_id}/approve", {})
    await outbox.drain(database)
    return orch, parts[1], team_id, event_id


async def test_approve_provisions_and_withdraw_removes(auth: AuthHarness, people: People) -> None:
    orch, db_part, team_id, _ = await setup(auth, people)
    env = await environment(auth, team_id)
    assert env is not None, "team.approved created the environment"
    assert env.state == "approved"
    await orch.reconcile_team(uuid.UUID(team_id))
    env = await environment(auth, team_id)
    assert env is not None
    assert env.state == "awaiting_repo"

    leader = await people(LEADER)
    await ok(leader, "POST", f"/api/teams/{team_id}/withdraw")
    await outbox.drain(await _db(auth))
    await orch.reconcile_team(uuid.UUID(team_id))
    assert await environment(auth, team_id) is None
    assert db_part.torn_down == [("Lamplight", 1)]

    async with (await _db(auth)).session() as db:
        delivered = (
            await db.scalars(
                select(OutboxDelivery.subscriber)
                .join(OutboxEvent, OutboxEvent.id == OutboxDelivery.outbox_event_id)
                .where(OutboxEvent.team_id == uuid.UUID(team_id))
                .where(OutboxDelivery.subscriber.like("team-environment-%"))
            )
        ).all()
        actions = (
            (
                await db.execute(
                    text(
                        "SELECT action FROM audit_events WHERE team_id = :t"
                        " AND action LIKE 'team_environment.%' ORDER BY seq"
                    ),
                    {"t": uuid.UUID(team_id)},
                )
            )
            .scalars()
            .all()
        )
    assert sorted(delivered) == ["team-environment-provision", "team-environment-remove"]
    assert actions[0] == "team_environment.provisioning_started"
    assert actions[-1] == "team_environment.removed"


async def test_rejection_after_approval_removes(auth: AuthHarness, people: People) -> None:
    orch, _, team_id, _ = await setup(auth, people)
    await orch.reconcile_team(uuid.UUID(team_id))
    manager = await people(MANAGER)
    await ok(manager, "POST", f"/api/teams/{team_id}/reject", {"reason": "Duplicate team"})
    await outbox.drain(await _db(auth))
    await orch.reconcile_team(uuid.UUID(team_id))
    assert await environment(auth, team_id) is None
