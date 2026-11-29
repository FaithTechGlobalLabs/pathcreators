"""A team's latest reading of its app (logs, pod states, a failed deploy's output), and where
it is kept between the worker that takes it and the gateway and API that show it.

Readings live in **Redis with an expiry** (``team_context_snapshot_ttl_seconds``, 10 minutes
by default) and nowhere else: never in Postgres, never in a log line. A reading that isn't
renewed (the app was removed, the event closed, the worker stopped) disappears by itself.
Without Redis (local development, tests) an in-process store stands in.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Protocol

import structlog
from pydantic import BaseModel, Field, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger(__name__)

KEY_PREFIX = "pc:team-context:v1:"


class PodStatus(BaseModel):
    pod: str
    phase: str
    ready: bool
    restarts: int
    reason: str | None = None
    """Why a container isn't running: ``CrashLoopBackOff``, ``ImagePullBackOff``…"""


class LogBlock(BaseModel):
    pod: str
    container: str
    previous: bool = False
    """The run before the latest restart: where a crash's error is."""
    init: bool = False
    """An init container (the template's database migration, ``migrate``)."""
    text: str
    truncated: bool = False


class BuildOutput(BaseModel):
    """The end of a failed deploy's log from GitHub Actions, secrets removed."""

    deployment_id: uuid.UUID
    run_id: int
    run_attempt: int
    commit_sha: str
    job: str | None = None
    failed_steps: list[str] = Field(default_factory=list)
    text: str = ""
    truncated: bool = False
    fetched_at: datetime


class TeamSnapshot(BaseModel):
    team_id: uuid.UUID
    collected_at: datetime
    namespace_ready: bool = True
    pods: list[PodStatus] = Field(default_factory=list)
    logs: list[LogBlock] = Field(default_factory=list)
    logs_error: str | None = None
    """Why the logs couldn't be read this time (plain words, no internals)."""
    build: BuildOutput | None = None
    build_error: str | None = None
    secrets_removed: int = 0


class SnapshotStore(Protocol):
    async def get(self, team_id: uuid.UUID) -> TeamSnapshot | None: ...

    async def put(self, snapshot: TeamSnapshot, ttl_seconds: int) -> None: ...

    async def delete(self, team_id: uuid.UUID) -> None: ...


class MemorySnapshotStore:
    """In-process (tests, local without Redis). Expiry is not enforced."""

    def __init__(self) -> None:
        self.items: dict[uuid.UUID, TeamSnapshot] = {}

    async def get(self, team_id: uuid.UUID) -> TeamSnapshot | None:
        return self.items.get(team_id)

    async def put(self, snapshot: TeamSnapshot, ttl_seconds: int) -> None:
        self.items[snapshot.team_id] = snapshot

    async def delete(self, team_id: uuid.UUID) -> None:
        self.items.pop(team_id, None)


class RedisSnapshotStore:
    """One JSON value per team, with an expiry. A Redis outage reads as "no reading yet"
    (logged): logs are a help, never a reason for a page or a tool call to fail."""

    def __init__(self, client: Redis) -> None:
        self.client = client

    @staticmethod
    def key(team_id: uuid.UUID) -> str:
        return f"{KEY_PREFIX}{team_id}"

    async def get(self, team_id: uuid.UUID) -> TeamSnapshot | None:
        try:
            raw = await self.client.get(self.key(team_id))
        except (RedisError, OSError) as exc:
            log.warning("team_context.store_unavailable", op="get", error=type(exc).__name__)
            return None
        if raw is None:
            return None
        try:
            return TeamSnapshot.model_validate_json(raw)
        except ValidationError:
            return None  # an older format: the next reading replaces it

    async def put(self, snapshot: TeamSnapshot, ttl_seconds: int) -> None:
        try:
            await self.client.set(
                self.key(snapshot.team_id), snapshot.model_dump_json(), ex=ttl_seconds
            )
        except (RedisError, OSError) as exc:
            log.warning("team_context.store_unavailable", op="put", error=type(exc).__name__)

    async def delete(self, team_id: uuid.UUID) -> None:
        try:
            await self.client.delete(self.key(team_id))
        except (RedisError, OSError) as exc:
            log.warning("team_context.store_unavailable", op="delete", error=type(exc).__name__)
