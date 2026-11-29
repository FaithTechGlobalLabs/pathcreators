"""Stand-ins for the lookups that other stories own, until they merge.

* ``UnavailableLookups``: the token lookup the gateway uses by default today. It **fails
  closed**: every token is unknown (401). E06.S1.T1 (builder tokens) replaces it with the
  real lookup via ``create_app(access=...)``.
* ``StubAccess``: an in-memory test double for tests and the local Claude Code demo. Tokens
  are kept only as HMAC-SHA256 digests, like the real store will.

Neither is ever wired into a deployed gateway by configuration: a test or a demo script has
to construct it in code.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from pathcreators.gateway.access.pipeline import (
    BuilderStatus,
    EventWindow,
    TeamStatus,
    TokenClaims,
)


class UnavailableLookups:
    """Refuses everyone until the real token and team lookups are wired in."""

    async def verify(self, token: str) -> TokenClaims | None:
        return None

    async def builder_status(self, builder_id: uuid.UUID, team_id: uuid.UUID) -> BuilderStatus:
        return BuilderStatus(on_team=False)

    async def team_status(self, team_id: uuid.UUID) -> TeamStatus | None:
        return None


@dataclass
class StubBuilder:
    builder_id: uuid.UUID
    team_id: uuid.UUID
    event_id: uuid.UUID
    token_id: uuid.UUID = field(default_factory=uuid.uuid4)
    on_team: bool = True
    suspended: bool = False


@dataclass
class StubAccess:
    """Builders, teams and event windows held in memory. Implements every lookup protocol."""

    pepper: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    builders: dict[str, StubBuilder] = field(default_factory=dict)
    """By token digest."""
    teams: dict[uuid.UUID, TeamStatus] = field(default_factory=dict)
    windows: dict[uuid.UUID, EventWindow] = field(default_factory=dict)

    def __repr__(self) -> str:
        return f"StubAccess(builders={len(self.builders)}, teams={len(self.teams)})"

    def _digest(self, token: str) -> str:
        return hmac.new(self.pepper, token.encode(), hashlib.sha256).hexdigest()

    def add_event(
        self,
        name: str = "Demo Build Night",
        *,
        opens_at: datetime | None = None,
        closes_at: datetime | None = None,
    ) -> uuid.UUID:
        now = datetime.now(UTC)
        event_id = uuid.uuid4()
        self.windows[event_id] = EventWindow(
            name=name,
            opens_at=opens_at or now - timedelta(hours=1),
            closes_at=closes_at or now + timedelta(hours=5),
        )
        return event_id

    def add_team(self, *, approved: bool = True, suspended: bool = False) -> uuid.UUID:
        team_id = uuid.uuid4()
        self.teams[team_id] = TeamStatus(approved=approved, suspended=suspended)
        return team_id

    def add_builder(
        self,
        token: str,
        *,
        team_id: uuid.UUID,
        event_id: uuid.UUID,
        on_team: bool = True,
        suspended: bool = False,
    ) -> StubBuilder:
        builder = StubBuilder(uuid.uuid4(), team_id, event_id, on_team=on_team, suspended=suspended)
        self.builders[self._digest(token)] = builder
        return builder

    @classmethod
    def with_one_builder(cls, token: str) -> StubAccess:
        stub = cls()
        event_id = stub.add_event()
        team_id = stub.add_team()
        stub.add_builder(token, team_id=team_id, event_id=event_id)
        return stub

    async def verify(self, token: str) -> TokenClaims | None:
        digest = self._digest(token)
        builder = next(
            (b for d, b in self.builders.items() if hmac.compare_digest(d, digest)), None
        )
        if builder is None:
            return None
        return TokenClaims(
            token_id=builder.token_id,
            builder_id=builder.builder_id,
            team_id=builder.team_id,
            event_id=builder.event_id,
        )

    async def builder_status(self, builder_id: uuid.UUID, team_id: uuid.UUID) -> BuilderStatus:
        for b in self.builders.values():
            if b.builder_id == builder_id and b.team_id == team_id:
                return BuilderStatus(on_team=b.on_team, suspended=b.suspended)
        return BuilderStatus(on_team=False)

    async def team_status(self, team_id: uuid.UUID) -> TeamStatus | None:
        return self.teams.get(team_id)

    async def window(self, event_id: uuid.UUID) -> EventWindow | None:
        return self.windows.get(event_id)
