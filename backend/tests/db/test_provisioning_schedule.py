"""Provisioning waits for the lead time (E13.S2, coordinator decision with E13.S3): a team's
environment is provisioned at ``max(approval, window_opens_at - lead)``, so the spend model's
"most it can cost" ceiling holds. Approving earlier records the request; the sweep starts
provisioning when the lead time arrives; the console shows when; a window change or a
re-approval re-schedules."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from pathcreators.db.session import Database
from pathcreators.domain.events.models import Event
from pathcreators.orchestrator.framework.engine import RECONCILE_JOB, Orchestrator
from pathcreators.orchestrator.framework.service import provisioning_starts_at
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.framework.views import environments_of_event
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted, seed_team
from tests.db.test_orchestrator import database, env_of  # noqa: F401 - fixture

SETTINGS = OrchestratorSettings(orchestrator_max_attempts=3)
LEAD = timedelta(hours=72)  # E13.S3's default spend_provisioning_lead_hours


def build(database: Database) -> tuple[Orchestrator, RecordingRunner, Clock, Scripted]:  # noqa: F811
    namespace = Scripted("namespace")
    runner, clock = RecordingRunner(), Clock()
    orch = Orchestrator(
        database, runner, [namespace], SETTINGS, clock=clock, provisioning_lead=LEAD
    )
    orch.install()
    return orch, runner, clock, namespace


async def opens_at(database: Database, event_id: uuid.UUID) -> Event:  # noqa: F811
    async with database.session() as s:
        event = await s.get(Event, event_id)
        assert event is not None
        return event


async def test_approved_early_waits_for_the_lead_time(database: Database) -> None:  # noqa: F811
    orch, runner, clock, namespace = build(database)
    async with database.session() as s:
        event_id, team_id = await seed_team(s)
        assert await orch.ensure_environment(s, team_id) is not None  # the request is recorded
        await s.commit()
    event = await opens_at(database, event_id)
    starts = provisioning_starts_at(event, LEAD)
    assert starts == event.window_opens_at - timedelta(hours=72)
    clock.now = starts - timedelta(days=3)

    await orch.reconcile_team(team_id)
    env, parts = await env_of(database, team_id)
    assert env.state == "approved"
    assert {p: r.state for p, r in parts.items()} == {"namespace": "pending"}
    assert namespace.calls == []  # nothing provisioned, nothing billable
    assert runner.deferred[-1][0] == RECONCILE_JOB
    assert runner.deferred[-1][2] == starts
    assert team_id not in await orch.sweep()

    # The console shows when it is scheduled for.
    async with database.session() as s:
        [shown], _ = await environments_of_event(
            s, event_id, default_limit_mb=1024, order=["namespace"], lead=LEAD, now=clock.now
        )
    assert shown.scheduled_for == starts

    # The lead time arrives: the sweep picks the team up and provisioning starts.
    clock.now = starts + timedelta(seconds=1)
    assert team_id in await orch.sweep()
    await orch.reconcile_team(team_id)
    env, _ = await env_of(database, team_id)
    assert env.state == "awaiting_repo"
    async with database.session() as s:
        [shown], _ = await environments_of_event(
            s, event_id, default_limit_mb=1024, order=["namespace"], lead=LEAD, now=clock.now
        )
    assert shown.scheduled_for is None


async def test_approved_after_the_lead_point_is_provisioned_at_once(
    database: Database,  # noqa: F811
) -> None:
    orch, _, clock, namespace = build(database)
    async with database.session() as s:
        event_id, team_id = await seed_team(s)
        await orch.ensure_environment(s, team_id)
        await s.commit()
    event = await opens_at(database, event_id)
    clock.now = event.window_opens_at - timedelta(hours=10)  # inside the lead time
    await orch.reconcile_team(team_id)
    assert (await env_of(database, team_id))[0].state == "awaiting_repo"
    assert len(namespace.calls) == 1


async def test_a_window_change_reschedules(database: Database) -> None:  # noqa: F811
    orch, _, clock, _ = build(database)
    async with database.session() as s:
        event_id, team_id = await seed_team(s)
        await orch.ensure_environment(s, team_id)
        await s.commit()
    event = await opens_at(database, event_id)
    clock.now = event.window_opens_at - timedelta(days=10)
    assert team_id not in await orch.sweep()
    # The manager moves the event a week earlier: now inside the lead time.
    async with database.session() as s:
        await s.execute(
            text(
                "UPDATE events SET starts_at = starts_at - interval '8 days',"
                " ends_at = ends_at - interval '8 days',"
                " build_starts_at = build_starts_at - interval '8 days',"
                " window_opens_at = window_opens_at - interval '8 days',"
                " window_closes_at = window_closes_at - interval '8 days' WHERE id = :e"
            ),
            {"e": event_id},
        )
        await s.commit()
    assert team_id in await orch.sweep()
    await orch.reconcile_team(team_id)
    assert (await env_of(database, team_id))[0].state == "awaiting_repo"


async def test_reapproval_mid_removal_waits_again(database: Database) -> None:  # noqa: F811
    orch, _, clock, namespace = build(database)
    async with database.session() as s:
        event_id, team_id = await seed_team(s)
        await orch.ensure_environment(s, team_id)
        await s.commit()
    event = await opens_at(database, event_id)
    async with database.session() as s:
        await s.execute(
            text("UPDATE team_environments SET state = 'removing' WHERE team_id = :t"),
            {"t": team_id},
        )
        await s.commit()
    clock.now = event.window_opens_at - timedelta(days=10)
    await orch.reconcile_team(team_id)  # approved again: back to Approved, and it waits
    env, parts = await env_of(database, team_id)
    assert env.state == "approved"
    assert namespace.calls == []
    assert {p: r.state for p, r in parts.items()} == {"namespace": "pending"}


async def test_requests_while_scheduled_say_when(
    database: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While provisioning waits for the lead time, "Create repository" and a manager's retry
    say when it is scheduled, not "not ready" or "nothing to retry"."""
    from pathcreators.domain import audit
    from pathcreators.orchestrator.framework import service
    from pathcreators.orchestrator.framework.service import EnvironmentRequestError

    monkeypatch.setattr(service, "provisioning_lead", lambda: LEAD)
    orch, _, _, _ = build(database)
    async with database.session() as s:
        event_id, team_id = await seed_team(s)
        await s.execute(  # an event a month away: provisioning is scheduled
            text(
                "UPDATE events SET starts_at = starts_at + interval '30 days',"
                " ends_at = ends_at + interval '30 days',"
                " build_starts_at = build_starts_at + interval '30 days',"
                " window_opens_at = window_opens_at + interval '30 days',"
                " window_closes_at = window_closes_at + interval '30 days' WHERE id = :e"
            ),
            {"e": event_id},
        )
        await orch.ensure_environment(s, team_id)
        await s.commit()
        actor = audit.Actor.user(uuid.UUID(int=9))
        for call in (
            service.retry(s, team_id, actor=actor),
            service.request_part(s, team_id, "repository", actor=actor),
            service.request_maintenance(s, team_id, "check", actor=actor),
            service.check_not_scheduled(s, team_id),
        ):
            with pytest.raises(EnvironmentRequestError, match="scheduled for") as refused:
                await call
            assert refused.value.code == "scheduled"
