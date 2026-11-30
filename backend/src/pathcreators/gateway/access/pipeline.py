"""The access-check pipeline (GW-01, GW-02, ADR-002), shared by the AI and design gateways.

Every request runs these steps in order; the first one that refuses ends it:

1. ``TokenStep``: the builder token is valid (``TokenVerifier``; the real one is E06.S1's
   ``security/device/lookup.py``). No token or a bad token: **401**. A token that only
   expired because its event's window closed (plus grace) is "event closed", a policy denial.
   So is a token the close job revoked (E13.S1, ``ClosedTokenSource``; real, from
   ``gateway/window``): revoking at close must not turn "event closed" into "sign in again".
   If the window was extended after that close, the token stays revoked and the builder is
   told to run ``creator login`` (``signed_out_at_close``). A token someone else ended (an
   organiser signed the computer out, the builder was taken off the team or the team was
   rejected or withdrawn, or the builder signed in on too many computers) is explained the
   same way (``RevokedToken``, E15.S2 pilot): otherwise Claude Code retries the 401 for
   minutes and the builder sees nothing. A token the builder ended with ``creator logout``
   stays a 401: Creator no longer has it, so Claude Code doesn't send it.
2. ``BuilderStep``: the builder is still a builder on the team (``BuilderDirectory``; real,
   from team membership, in ``directory.py``).
   A builder suspended by an event manager (GW-08, ``suspensions.py``) is refused here.
3. ``TeamApprovedStep``: the team is approved and not suspended (``TeamDirectory``; real, from
   the team's status, E05.S4, and its suspension, E06.S4).
4. ``EventWindowStep``: now is inside the event's AI window (``EventWindowSource``; real,
   from the ``events`` table, in ``gateway/window``). Close early and extend (EVT-03) move the
   window; "event closed" and "not open yet" are refused here.

Cached answers in steps 1-4 are dropped on every gateway replica when access changes (Redis
pub/sub, ``invalidation.py``); their short lifetime is the fallback.

5. ``QuotaStep`` (``gateway/quota``, E06.S3): the team's AI quota, its event's spend cap and
   its rate limits (GW-02, GW-06). It is the last step, so a request it admits holds a lease
   (``AccessGrant.quota_lease``) that the metering sink settles with the real cost.

Steps 2-5 are **policy denials**: 429 with ``x-should-retry: false``, because Claude Code shows
a 429 at once while it retries 401/403 for about four minutes (E02.S1 error matrix). Short,
self-clearing refusals (rate limit, too many requests at once) carry ``retry_after``, and may
let Claude Code retry by itself (``retry``).

Messages are what the builder reads inside Claude Code: plain words and one next step.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class DenialKind(StrEnum):
    AUTH = "auth"
    """No valid builder token: 401."""
    POLICY = "policy"
    """Valid token, but not allowed right now: 429 + x-should-retry: false."""


class AccessDenied(Exception):  # noqa: N818 - a refusal, not a malfunction
    def __init__(
        self,
        code: str,
        message: str,
        kind: DenialKind = DenialKind.POLICY,
        *,
        retry_after: int | None = None,
        retry: bool = False,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.kind = kind
        self.retry_after = retry_after
        """Seconds until trying again makes sense (sent as ``retry-after``)."""
        self.retry = retry
        """Let the client retry by itself (``x-should-retry: true``)."""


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
    "opens {opens}.",
    "event_closed": "PathCreators: event closed. The build window for {event} has ended, so AI "
    "access is off. Your code is safe in your team repo.",
    "event_unknown": "PathCreators: we can't find the event your sign-in belongs to. Run "
    "`creator login` again.",
    # A token an organiser revoked (console "Sign out this computer", the alerts panel, or
    # `python -m pathcreators.security.device revoke`), and one retired by a newer sign-in.
    "signed_out_by_organiser": "PathCreators: an organiser signed this computer out. Run "
    "`creator login` to sign in again; if you don't know why, talk to an organiser at the "
    "help desk.",
    "signed_out_replaced": "PathCreators: you signed in on another computer, so this one was "
    "signed out. Run `creator login` here to use it again.",
    # A token revoked when the window closed, after the window was extended again (E13.S1).
    "signed_out_at_close": "PathCreators: AI access for {event} was opened again after it "
    "closed. Computers were signed out at the close, so run `creator login` to sign in again.",
    # Quota and rate limits (E06.S3, GW-02, GW-06). "team quota reached" is the phrase the
    # acceptance criterion and the Creator docs use: keep it at the start.
    "quota_budget": "PathCreators: team quota reached. Your team has used all of its AI "
    "budget for {event}, so AI access is paused. Your code is safe in your repo. If you "
    "need more, ask an organiser at the help desk.",
    "quota_spend_cap": "PathCreators: team quota reached. Your team has reached the spend cap "
    "for {event}, so AI access is paused. Your code is safe in your repo. If you need more, "
    "ask an organiser at the help desk.",
    "quota_tokens": "PathCreators: team quota reached. Your team has used all of its AI tokens "
    "for {event}, so AI access is paused. If you need more, ask an organiser at the help desk.",
    "quota_requests": "PathCreators: team quota reached. Your team has used all of its AI "
    "requests for {event}, so AI access is paused. If you need more, ask an organiser at the "
    "help desk.",
    "quota_finishing": "PathCreators: your team is almost out of AI budget and other requests "
    "are still finishing. Try again in a few seconds.",
    "rate_limited": "PathCreators: your team is sending AI requests too fast (all builders "
    "together). Try again in {wait}.",
    "too_many_at_once": "PathCreators: your team has {count} AI requests running at once, the "
    "most allowed. Try again in a few seconds.",
    "quota_not_ready": "PathCreators: your team's AI budget is still being set up. Try again "
    "in a minute; if this keeps happening, tell an organiser.",
    "quota_unavailable": "PathCreators: we can't check your team's AI budget right now, so AI "
    "access is paused for a moment. Try again in a minute.",
}


@dataclass(frozen=True)
class TokenClaims:
    """What a valid builder token says (E06.S1: tokens are scoped to builder + team + event)."""

    token_id: uuid.UUID
    builder_id: uuid.UUID
    team_id: uuid.UUID
    event_id: uuid.UUID


@dataclass(frozen=True)
class ExpiredToken:
    """A real, unrevoked token whose event's AI window closed more than the grace period ago.
    The gateway answers "event closed" (429, no retry), not "sign in again" (401): signing in
    again wouldn't help, and Claude Code would retry a 401 for minutes (E06.S4)."""

    claims: TokenClaims
    event_name: str


@dataclass(frozen=True)
class SignedOutAtClose:
    """A token the close job revoked (E13.S1) whose event's window was extended since. It
    stays revoked (revoked tokens never come back, E06.S1): the builder signs in again."""

    claims: TokenClaims
    event_name: str


@dataclass(frozen=True)
class RevokedToken:
    """A token revoked before its event closed, for a reason the builder didn't choose
    (``RevokedReason``: an organiser's sign-out, removal from the team, the team rejected or
    withdrawn, or replaced by a newer sign-in). The gateway says why (429, no retry), because
    Claude Code retries a 401 for minutes before it shows anything (E15.S2 pilot)."""

    claims: TokenClaims
    event_name: str
    reason: str


REVOKED_MESSAGES = {
    "admin": "signed_out_by_organiser",
    "replaced": "signed_out_replaced",
    "member_removed": "builder_not_on_team",
    "member_left": "builder_not_on_team",
    "no_longer_builder": "builder_not_on_team",
    "team_rejected": "team_rejected",
    "team_withdrawn": "team_withdrawn",
}
"""Revocation reasons the token step explains, and the message each gets. ``signed_out``
(``creator logout``) and ``event_closed`` (handled as above) are not here."""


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
    timezone: str = "UTC"
    """The event's IANA zone: builders read the opening time in it, as the event shows it."""

    def opening_time(self) -> str:
        """``on Fri 10 Mar at 18:00 (Asia/Beirut time)``; UTC if the zone is unknown."""
        try:
            zone = ZoneInfo(self.timezone)
            label = self.timezone
        except (ZoneInfoNotFoundError, ValueError):
            zone, label = ZoneInfo("UTC"), "UTC"
        local = self.opens_at.astimezone(zone)
        return f"on {local:%a} {local.day} {local:%b} at {local:%H:%M} ({label} time)"


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> TokenClaims | ExpiredToken | None:
        """The claims of a valid token; ``ExpiredToken`` once its event's window has closed
        (plus grace); ``None`` for anything else (malformed, unknown, revoked, disabled)."""
        ...


@runtime_checkable
class ClosedTokenSource(Protocol):
    async def closed_token(
        self, token: str, now: datetime
    ) -> ExpiredToken | SignedOutAtClose | RevokedToken | None:
        """For a token the verifier refused: ``ExpiredToken`` if the close job revoked it and
        its event's window is still closed, ``SignedOutAtClose`` if the window has been
        extended since, ``RevokedToken`` if it was revoked for a reason in
        ``REVOKED_MESSAGES``, ``None`` otherwise (it stays a 401)."""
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
    route: str = "/v1/messages"
    """``/v1/messages/count_tokens`` is checked, and rate limited in a bucket of its own (F-02),
    but never counted against a quota."""
    content_length: int | None = None
    """The declared body size, for the quota step's admission reservation."""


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
    quota_lease: str | None = None
    """The quota step's lease for this request, settled after the response (E06.S3)."""
    quota_reserved: int = 0
    """What the lease reserved, in micro-dollars."""


class AccessStep(Protocol):
    name: str

    async def check(self, ctx: AccessContext) -> None:
        """Return to allow; raise ``AccessDenied`` to refuse."""
        ...


class TokenStep:
    name = "token"

    def __init__(self, verifier: TokenVerifier, closed: ClosedTokenSource | None = None) -> None:
        self.verifier = verifier
        self.closed = closed

    async def check(self, ctx: AccessContext) -> None:
        token = ctx.caller.token
        if not token:
            raise AccessDenied("no_token", MESSAGES["no_token"], DenialKind.AUTH)
        claims: TokenClaims | ExpiredToken | SignedOutAtClose | RevokedToken | None
        claims = await self.verifier.verify(token)
        if claims is None and self.closed is not None:
            claims = await self.closed.closed_token(token, ctx.caller.now)
        if claims is None:
            raise AccessDenied("bad_token", MESSAGES["bad_token"], DenialKind.AUTH)
        if isinstance(claims, ExpiredToken):
            raise AccessDenied(
                "event_closed", MESSAGES["event_closed"].format(event=claims.event_name)
            )
        if isinstance(claims, SignedOutAtClose):
            raise AccessDenied(
                "signed_out_at_close",
                MESSAGES["signed_out_at_close"].format(event=claims.event_name),
            )
        if isinstance(claims, RevokedToken):
            code = REVOKED_MESSAGES[claims.reason]
            raise AccessDenied(code, MESSAGES[code])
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
                MESSAGES["window_not_open"].format(event=window.name, opens=window.opening_time()),
            )
        if now >= window.closes_at:
            raise AccessDenied("event_closed", MESSAGES["event_closed"].format(event=window.name))
        ctx.window = window


class AccessPipeline:
    """The steps every request runs. Each gateway (AI today, design with E10) builds one; it
    must start with the token step and include the event window step, so no gateway can be
    put together that forgets to stop at the event's close (GW-07, DES-05, CLS-01)."""

    def __init__(self, steps: Sequence[AccessStep]) -> None:
        if not steps or steps[0].name != "token":
            raise ValueError("the access pipeline must start with the token step")
        if not any(s.name == "window" for s in steps):
            raise ValueError("the access pipeline must check the event window")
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
            quota_lease=ctx.notes.get("quota_lease"),
            quota_reserved=int(ctx.notes.get("quota_reserved", "0")),
        )

    def with_step(self, step: AccessStep) -> AccessPipeline:
        """This pipeline with ``step`` appended (the gateway adds the quota step last)."""
        return AccessPipeline([*self.steps, step])


def standard_pipeline(
    *,
    tokens: TokenVerifier,
    builders: BuilderDirectory,
    teams: TeamDirectory,
    windows: EventWindowSource,
    closed: ClosedTokenSource | None = None,
) -> AccessPipeline:
    """token → builder → team approved → event window (GW-02).

    ``closed`` explains tokens the close job revoked (E13.S1). Left out, the window source
    answers if it can (``gateway/window``'s ``DbEventWindows`` does), so every gateway built
    on the database window source refuses them with "event closed", without wiring of its own.
    """
    if closed is None and isinstance(windows, ClosedTokenSource):
        closed = windows
    return AccessPipeline(
        [
            TokenStep(tokens, closed),
            BuilderStep(builders),
            TeamApprovedStep(teams),
            EventWindowStep(windows),
        ]
    )
