"""Helpers for orchestrator tests: seeded teams, scripted reconcilers, a clock and a runner
that records instead of running."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.orchestrator.framework import PartResult, ReconcileContext, ReconcileError
from pathcreators.orchestrator.framework.runner import JobHandler
from tests.db._events_support import insert_event


async def seed_team(
    db: AsyncSession,
    *,
    event_id: uuid.UUID | None = None,
    name: str = "Lumen",
    status: str = "approved",
) -> tuple[uuid.UUID, uuid.UUID]:
    """An event (if not given), a leader and a team with that status. Returns (event, team)."""
    event_id = await insert_event(db, event_id)
    user_id = uuid.uuid4()
    await db.execute(
        text("INSERT INTO users (id, email, display_name) VALUES (:id, :email, 'Leader')"),
        {"id": user_id, "email": f"{user_id.hex}@example.org"},
    )
    team_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
            " VALUES (:id, :event, :name, :leader, :status)"
        ),
        {"id": team_id, "event": event_id, "name": name, "leader": user_id, "status": status},
    )
    await db.commit()
    return event_id, team_id


@dataclass
class Clock:
    now: datetime = field(default_factory=lambda: datetime.now(UTC).replace(microsecond=0))
    """Starts at the real time: test events are placed relative to it."""

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@dataclass
class RecordingRunner:
    handlers: dict[str, JobHandler] = field(default_factory=dict)
    deferred: list[tuple[str, dict[str, Any], datetime | None]] = field(default_factory=list)

    def register(self, name: str, handler: JobHandler, *, every: float | None = None) -> None:
        self.handlers[name] = handler

    async def defer(
        self,
        name: str,
        payload: dict[str, Any] | None = None,
        *,
        lock: str | None = None,
        run_at: datetime | None = None,
    ) -> None:
        self.deferred.append((name, dict(payload or {}), run_at))

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None


Outcome = Callable[[ReconcileContext], PartResult]


@dataclass
class Scripted:
    """A reconciler whose behaviour per team is a function of the attempt; records calls."""

    part: str
    depends_on: tuple[str, ...] = ()
    title: str = "Scripted"
    fail_teams: dict[str, int] = field(default_factory=dict)
    """team name -> number of attempts that fail before it succeeds (-1: always)."""
    retryable: bool = True
    calls: list[tuple[str, int, bool]] = field(default_factory=list)
    crash: bool = False
    fail_teardown: dict[str, int] = field(default_factory=dict)
    """team name -> teardown attempts that fail first (-1: always)."""
    torn_down: list[tuple[str, int]] = field(default_factory=list)
    maintained: list[tuple[str, str]] = field(default_factory=list)

    async def teardown(self, ctx: ReconcileContext) -> None:
        self.torn_down.append((ctx.spec.team_name, ctx.attempt))
        failures = self.fail_teardown.get(ctx.spec.team_name, 0)
        if failures == -1 or ctx.attempt <= failures:
            raise ReconcileError(f"{self.part} teardown broke for {ctx.spec.team_name}")

    async def maintain(self, env: Any, action: str, now: datetime) -> None:
        if self.part != "database":
            raise AttributeError("maintain")
        self.maintained.append((str(env.team_id), action))
        env.database_size_state = "cleanup" if action == "cleanup" else "ok"

    async def reconcile(self, ctx: ReconcileContext) -> PartResult:
        self.calls.append((ctx.spec.team_name, ctx.attempt, ctx.reprovision))
        failures = self.fail_teams.get(ctx.spec.team_name, 0)
        if failures == -1 or ctx.attempt <= failures:
            if self.crash:
                raise RuntimeError("password=hunter2 should never reach the console")
            raise ReconcileError(
                f"{self.part} broke for {ctx.spec.team_name}", retryable=self.retryable
            )
        return PartResult(
            details={self.part: ctx.spec.namespace},
            db_secret_ref=(f"{ctx.spec.namespace}/team-db" if self.part == "database" else None),
        )
