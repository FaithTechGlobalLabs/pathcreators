"""The access-check pipeline (GW-01, GW-02, ADR-002), shared by the AI and design gateways.

Every request runs these steps in order; the first one that refuses ends it:

1. ``TokenStep``: the builder token is valid (``TokenVerifier``; the real one is E06.S1's
   ``security/device/lookup.py``). No token or a bad token: **401**.
2. ``BuilderStep``: the builder is still a builder on the team (``BuilderDirectory``; real,
   from team membership, in ``directory.py``).
3. ``TeamApprovedStep``: the team is approved and not suspended (``TeamDirectory``; real, from
   the team's status; E05.S4 sets it, E06.S4 adds suspension).
4. ``EventWindowStep``: now is inside the event's AI window (``EventWindowSource``; real,
   from the ``events`` table, in ``gateway/window``).

Steps 2-4 are **policy denials**: 429 with ``x-should-retry: false``, because Claude Code shows
a 429 at once while it retries 401/403 for about four minutes (E02.S1 error matrix). The quota
check (E06.S3) is another step appended to the list; nothing here changes for it.

Messages are what the builder reads inside Claude Code: plain words and one next step.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class DenialKind(StrEnum):
    AUTH = "auth"
    """No valid builder token: 401."""
    POLICY = "policy"
    """Valid token, but not allowed right now: 429 + x-should-retry: false."""


class AccessDenied(Exception):  # noqa: N818 - a refusal, not a malfunction
    def __init__(self, code: str, message: str, kind: DenialKind = DenialKind.POLICY) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.kind = kind


MESSAGES = {
    "no_token": "PathCreators: this device is not signed in (no builder token). Run "
    "`creator login`, then try again.",
    "bad_token": "PathCreators: your builder token is not valid or has expired. Run "
    "`creator login` to sign in again.",
    "builder_not_on_team": "PathCreators: you are no longer a builder on this team, so AI "
    "access is off. Ask your team leader to check the team page.",
    "builder_suspended": "PathCreators: your AI access is paused by the event team. Please "
    "talk to an organiser at the help desk.",
    "team_not_approved": "PathCreators: your team is not approved for this event yet, so AI "
    "access is off. Your team leader can check the team page.",
    "team_rejected": "PathCreators: your team wasn't approved for this event, so AI access "
    "is off. Your team leader can see why on the team page.",
    "team_withdrawn": "PathCreators: your team was withdrawn from this event, so AI access "
    "is off. If that's a mistake, talk to your team leader or an organiser.",
    "team_suspended": "PathCreators: your team's AI access is paused by the event team. "
    "Please talk to an organiser at the help desk.",
    "window_not_open": "PathCreators: the build window for {event} has not opened yet. It "
    "opens at {opens} UTC.",
    "event_closed": "PathCreators: event closed. The build window for {event} has ended, so AI "
    "access is off. Your code is safe in your team repo.",
    "event_unknown": "PathCreators: we can't find the event your sign-in belongs to. Run "
    "`creator login` again.",
}


@dataclass(frozen=True)
class TokenClaims:
    """What a valid builder token says (E06.S1: tokens are scoped to builder + team + event)."""

    token_id: uuid.UUID
    builder_id: uuid.UUID
    team_id: uuid.UUID
    event_id: uuid.UUID


@dataclass(frozen=True)
class BuilderStatus:
    on_team: bool
    suspended: bool = False


@dataclass(frozen=True)
class TeamStatus:
    approved: bool
    suspended: bool = False
    rejected: bool = False
    withdrawn: bool = False


@dataclass(frozen=True)
class EventWindow:
    name: str
    opens_at: datetime
    closes_at: datetime


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> TokenClaims | None:
        """The claims of a valid token, or ``None`` (unknown, revoked or expired)."""
        ...


class BuilderDirectory(Protocol):
    async def builder_status(self, builder_id: uuid.UUID, team_id: uuid.UUID) -> BuilderStatus: ...


class TeamDirectory(Protocol):
    async def team_status(self, team_id: uuid.UUID) -> TeamStatus | None: ...


class EventWindowSource(Protocol):
    async def window(self, event_id: uuid.UUID) -> EventWindow | None: ...


@dataclass(frozen=True)
class Caller:
    """What the gateway knows before any check: the token and the time."""

    token: str | None
    now: datetime


@dataclass
class AccessContext:
    caller: Caller
    claims: TokenClaims | None = None
    window: EventWindow | None = None
    notes: dict[str, str] = field(default_factory=dict)

    @property
    def verified(self) -> TokenClaims:
        if self.claims is None:
            raise RuntimeError("the token step must run first")
        return self.claims


@dataclass(frozen=True)
class AccessGrant:
    """Who the request is for, once every step passed. Ids only: no names, no content."""

    token_id: uuid.UUID
    builder_id: uuid.UUID
    team_id: uuid.UUID
    event_id: uuid.UUID


class AccessStep(Protocol):
    name: str

    async def check(self, ctx: AccessContext) -> None:
        """Return to allow; raise ``AccessDenied`` to refuse."""
        ...


class TokenStep:
    name = "token"

    def __init__(self, verifier: TokenVerifier) -> None:
        self.verifier = verifier

    async def check(self, ctx: AccessContext) -> None:
        token = ctx.caller.token
        if not token:
            raise AccessDenied("no_token", MESSAGES["no_token"], DenialKind.AUTH)
        claims = await self.verifier.verify(token)
        if claims is None:
            raise AccessDenied("bad_token", MESSAGES["bad_token"], DenialKind.AUTH)
        ctx.claims = claims


class BuilderStep:
    name = "builder"

    def __init__(self, directory: BuilderDirectory) -> None:
        self.directory = directory

    async def check(self, ctx: AccessContext) -> None:
        claims = ctx.verified
        status = await self.directory.builder_status(claims.builder_id, claims.team_id)
        if not status.on_team:
            raise AccessDenied("builder_not_on_team", MESSAGES["builder_not_on_team"])
        if status.suspended:
            raise AccessDenied("builder_suspended", MESSAGES["builder_suspended"])


class TeamApprovedStep:
    name = "team"

    def __init__(self, directory: TeamDirectory) -> None:
        self.directory = directory

    async def check(self, ctx: AccessContext) -> None:
        status = await self.directory.team_status(ctx.verified.team_id)
        if status is not None and status.withdrawn:
            raise AccessDenied("team_withdrawn", MESSAGES["team_withdrawn"])
        if status is not None and status.rejected:
            raise AccessDenied("team_rejected", MESSAGES["team_rejected"])
        if status is None or not status.approved:
            raise AccessDenied("team_not_approved", MESSAGES["team_not_approved"])
        if status.suspended:
            raise AccessDenied("team_suspended", MESSAGES["team_suspended"])


class EventWindowStep:
    name = "window"

    def __init__(self, windows: EventWindowSource) -> None:
        self.windows = windows

    async def check(self, ctx: AccessContext) -> None:
        window = await self.windows.window(ctx.verified.event_id)
        if window is None:
            raise AccessDenied("event_unknown", MESSAGES["event_unknown"])
        now = ctx.caller.now
        if now < window.opens_at:
            raise AccessDenied(
                "window_not_open",
                MESSAGES["window_not_open"].format(
                    event=window.name, opens=window.opens_at.strftime("%Y-%m-%d %H:%M")
                ),
            )
        if now >= window.closes_at:
            raise AccessDenied("event_closed", MESSAGES["event_closed"].format(event=window.name))
        ctx.window = window


class AccessPipeline:
    def __init__(self, steps: Sequence[AccessStep]) -> None:
        if not steps or steps[0].name != "token":
            raise ValueError("the access pipeline must start with the token step")
        self.steps = list(steps)

    @property
    def step_names(self) -> list[str]:
        return [s.name for s in self.steps]

    async def authorize(self, caller: Caller) -> AccessGrant:
        ctx = AccessContext(caller=caller)
        for step in self.steps:
            await step.check(ctx)
        claims = ctx.verified
        return AccessGrant(
            token_id=claims.token_id,
            builder_id=claims.builder_id,
            team_id=claims.team_id,
            event_id=claims.event_id,
        )


def standard_pipeline(
    *,
    tokens: TokenVerifier,
    builders: BuilderDirectory,
    teams: TeamDirectory,
    windows: EventWindowSource,
) -> AccessPipeline:
    """token → builder → team approved → event window (GW-02)."""
    return AccessPipeline(
        [
            TokenStep(tokens),
            BuilderStep(builders),
            TeamApprovedStep(teams),
            EventWindowStep(windows),
        ]
    )
