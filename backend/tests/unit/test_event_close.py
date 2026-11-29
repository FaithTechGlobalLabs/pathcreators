"""E13.S1 rules without a database: the token step for tokens a close revoked, the pipeline's
guard on the window step, the close reminders' timing, time formats and copy (with and without
the close policy)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.event_close.reminders import (
    TEMPLATE,
    TEMPLATES,
    Recipient,
    clock,
    day_before,
    email_context,
    reminder_due,
    when_long,
    when_short,
)
from pathcreators.gateway.access.invalidation import EVERYTHING, Invalidation, caches_of
from pathcreators.gateway.access.pipeline import (
    AccessDenied,
    AccessPipeline,
    BuilderStep,
    Caller,
    DenialKind,
    ExpiredToken,
    SignedOutAtClose,
    TeamApprovedStep,
    TokenClaims,
    TokenStep,
    standard_pipeline,
)
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.access.subscribers import TYPES, invalidation_for
from pathcreators.gateway.proxy.errors import GatewayError
from pathcreators.gateway.window.source import DbEventWindows
from pathcreators.outbox import DomainEvent

NOW = datetime(2030, 3, 14, 18, 0, tzinfo=UTC)
CLAIMS = TokenClaims(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())


class Revoked:
    """A verifier that refuses every token (as E06.S1's does for a revoked one)."""

    async def verify(self, token: str) -> None:
        return None


class Closed:
    def __init__(self, answer: ExpiredToken | SignedOutAtClose | None) -> None:
        self.answer = answer
        self.asked: list[str] = []

    async def closed_token(
        self, token: str, now: datetime
    ) -> ExpiredToken | SignedOutAtClose | None:
        self.asked.append(token)
        return self.answer


async def _refusal(pipeline: AccessPipeline, token: str = "pcb_x") -> GatewayError:  # noqa: S107
    with pytest.raises(AccessDenied) as denied:
        await pipeline.authorize(Caller(token=token, now=NOW))
    return GatewayError.from_denial(denied.value)


# --- the token step ---------------------------------------------------------------------------


async def test_a_token_revoked_at_close_says_event_closed_not_sign_in_again() -> None:
    stub = StubAccess()
    closed = Closed(ExpiredToken(CLAIMS, "Build Night Beirut"))
    pipeline = standard_pipeline(
        tokens=Revoked(), builders=stub, teams=stub, windows=stub, closed=closed
    )
    error = await _refusal(pipeline)
    assert (error.status, error.retry, error.code) == (429, False, "event_closed")
    assert error.message.startswith("PathCreators: event closed. The build window for Build")
    assert closed.asked == ["pcb_x"]


async def test_after_an_extension_a_revoked_token_is_told_to_sign_in_again() -> None:
    stub = StubAccess()
    closed = Closed(SignedOutAtClose(CLAIMS, "Build Night Beirut"))
    pipeline = standard_pipeline(
        tokens=Revoked(), builders=stub, teams=stub, windows=stub, closed=closed
    )
    error = await _refusal(pipeline)
    # 429 without retry: Claude Code shows it at once (a 401 it would retry for minutes).
    assert (error.status, error.retry, error.code) == (429, False, "signed_out_at_close")
    assert "Build Night Beirut was opened again" in error.message
    assert "run `creator login` to sign in again" in error.message


async def test_a_token_no_close_revoked_stays_401() -> None:
    stub = StubAccess()
    pipeline = standard_pipeline(
        tokens=Revoked(), builders=stub, teams=stub, windows=stub, closed=Closed(None)
    )
    error = await _refusal(pipeline)
    assert (error.status, error.code) == (401, "bad_token")


async def test_no_token_never_asks_the_closed_source() -> None:
    stub = StubAccess()
    closed = Closed(ExpiredToken(CLAIMS, "x"))
    step = TokenStep(Revoked(), closed)
    pipeline = AccessPipeline([step, *standard_pipeline(
        tokens=stub, builders=stub, teams=stub, windows=stub
    ).steps[1:]])  # fmt: skip
    with pytest.raises(AccessDenied) as denied:
        await pipeline.authorize(Caller(token=None, now=NOW))
    assert denied.value.kind is DenialKind.AUTH
    assert closed.asked == []


def test_the_database_window_source_explains_closed_tokens_by_itself() -> None:
    """Any gateway built with ``standard_pipeline`` on ``DbEventWindows`` (the AI gateway, and
    the design gateway E10 adds) refuses revoked-at-close tokens without wiring of its own."""
    stub = StubAccess()
    windows = DbEventWindows(lambda: None)  # type: ignore[arg-type,return-value]
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=windows)
    token_step = pipeline.steps[0]
    assert isinstance(token_step, TokenStep)
    assert token_step.closed is windows
    # The in-memory test double has no closed tokens: nothing is wired.
    plain = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub)
    assert isinstance(plain.steps[0], TokenStep)
    assert plain.steps[0].closed is None


def test_no_pipeline_can_leave_out_the_window_step() -> None:
    stub = StubAccess()
    with pytest.raises(ValueError, match="event window"):
        AccessPipeline([TokenStep(stub), BuilderStep(stub), TeamApprovedStep(stub)])


def test_the_closed_tokens_cache_is_dropped_once_per_invalidation() -> None:
    stub = StubAccess()
    windows = DbEventWindows(lambda: None)  # type: ignore[arg-type,return-value]
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=windows)
    caches = caches_of(pipeline)
    assert caches.count(windows) == 1  # the token step's and the window step's: once

    closed = windows.closed
    a, b = uuid.uuid4(), uuid.uuid4()
    from pathcreators.gateway.window.closed import _Closed

    for n, event in enumerate((a, b)):
        entry = _Closed(TokenClaims(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), event), "E", NOW)
        closed._cache.put(bytes([n]), entry, closed._cache.ticket())
    windows.forget_access(Invalidation("event", event_id=a))
    assert len(closed._cache) == 1
    assert closed._cache.get(bytes([1]))[0]
    windows.forget_access(Invalidation("team", team_id=uuid.uuid4()))
    assert len(closed._cache) == 1
    windows.forget_access(EVERYTHING)
    assert len(closed._cache) == 0


def test_the_close_event_drops_the_event_on_every_gateway() -> None:
    assert "event.access_closed" in TYPES
    event_id = uuid.uuid4()
    change = invalidation_for(
        DomainEvent(
            id=uuid.uuid4(),
            seq=1,
            type="event.access_closed",
            payload={"event_id": str(event_id)},
            occurred_at=NOW,
        )
    )
    assert change == Invalidation("event", event_id=event_id)


# --- when the reminders go ----------------------------------------------------------------------


def test_the_day_before_reminder_then_the_last_hour_one() -> None:
    closes = NOW
    assert reminder_due(closes, closes - timedelta(hours=25)) is None
    assert reminder_due(closes, closes - timedelta(hours=24)) == 24
    assert reminder_due(closes, closes - timedelta(hours=12, seconds=1)) == 24
    # Not later than T-12 h: a late one is skipped; the last-hour one follows.
    assert reminder_due(closes, closes - timedelta(hours=12)) is None
    assert reminder_due(closes, closes - timedelta(hours=2)) is None
    assert reminder_due(closes, closes - timedelta(hours=1)) == 1
    assert reminder_due(closes, closes - timedelta(minutes=1)) == 1
    assert reminder_due(closes, closes) is None  # closed (early closes included): nothing


def test_a_window_shorter_than_a_day_gets_only_the_last_hour_reminder() -> None:
    closes = NOW
    build_night = closes - timedelta(hours=5)
    assert reminder_due(closes, closes - timedelta(hours=20), opens_at=build_night) is None
    assert reminder_due(closes, closes - timedelta(minutes=30), opens_at=build_night) == 1
    a_weekend = closes - timedelta(days=2)
    assert reminder_due(closes, closes - timedelta(hours=20), opens_at=a_weekend) == 24


def test_the_day_before_across_the_autumn_clock_change() -> None:
    # London goes back to winter time at 01:00 UTC on 27 October 2030. A close at 10 pm local
    # that evening (22:00 UTC) gets its day-before reminder at 10 pm local the day before
    # (21:00 UTC, still summer time): 25 hours earlier.
    closes = datetime(2030, 10, 27, 22, 0, tzinfo=UTC)
    assert day_before(closes, "Europe/London") == datetime(2030, 10, 26, 21, 0, tzinfo=UTC)
    early = datetime(2030, 10, 26, 20, 59, tzinfo=UTC)
    assert reminder_due(closes, early, "Europe/London") is None
    assert reminder_due(closes, datetime(2030, 10, 26, 21, 0, tzinfo=UTC), "Europe/London") == 24


def test_the_day_before_is_the_same_wall_clock_time_across_a_clock_change() -> None:
    # London moves to summer time at 01:00 UTC on 31 March 2030. A close at 10 pm local that
    # evening (21:00 UTC) gets its day-before reminder at 10 pm local the day before (22:00
    # UTC): 23 hours earlier, not 24.
    closes = datetime(2030, 3, 31, 21, 0, tzinfo=UTC)
    assert day_before(closes, "Europe/London") == datetime(2030, 3, 30, 22, 0, tzinfo=UTC)
    assert reminder_due(closes, datetime(2030, 3, 30, 21, 30, tzinfo=UTC), "Europe/London") is None
    assert reminder_due(closes, datetime(2030, 3, 30, 22, 0, tzinfo=UTC), "Europe/London") == 24
    assert day_before(closes, "Not/AZone") == closes - timedelta(days=1)  # UTC fallback


def test_times_are_in_the_event_zone_with_am_and_pm() -> None:
    closes = datetime(2030, 3, 14, 20, 0, tzinfo=UTC)  # 10 pm in Beirut (UTC+2)
    assert clock(closes, "Asia/Beirut") == "10:00 pm"
    assert when_long(closes, "Asia/Beirut") == "on Thursday 14 March at 10:00 pm (Asia/Beirut time)"
    assert when_short(closes, "Asia/Beirut") == "Thu 14 Mar at 10:00 pm"
    assert clock(datetime(2030, 3, 14, 22, 30, tzinfo=UTC), "Asia/Beirut") == "12:30 am"
    assert clock(datetime(2030, 3, 14, 10, 5, tzinfo=UTC), "Asia/Beirut") == "12:05 pm"
    assert when_long(closes, "Nowhere/Land").endswith("at 8:00 pm (UTC time)")


# --- the copy -----------------------------------------------------------------------------------


class _Event:
    id = uuid.uuid4()
    name = "Build Night Beirut"
    timezone = "Asia/Beirut"
    window_closes_at = datetime(2030, 3, 14, 20, 0, tzinfo=UTC)


def _render(hours_before: int, policy: ClosePolicySettings | None = None, **person: Any) -> Any:
    who = Recipient(
        user_id=uuid.uuid4(),
        email="maya@example.org",
        name=person.pop("name", "Maya"),
        team_id=uuid.UUID(int=7),
        team_name="Lamplight",
        repo_url=person.pop("repo_url", None),
        board_url=person.pop("board_url", None),
    )
    context = email_context(
        _Event(),  # type: ignore[arg-type]
        who,
        hours_before,
        policy=policy or ClosePolicySettings(),
        public_base_url="https://pathcreators.example/",
    )
    return TEMPLATES.render(TEMPLATE, **context)


def test_the_day_before_reminder_explains_how_to_keep_your_work() -> None:
    mail = _render(
        24,
        ClosePolicySettings(close_policy_enabled=False),
        repo_url="https://github.com/faithtech/lamplight",
        board_url="https://miro.com/app/board/abc=/",
    )
    assert mail.subject == "AI access for Build Night Beirut ends Thu 14 Mar at 10:00 pm"
    text = mail.text
    assert "ends on Thursday 14 March at 10:00 pm (Asia/Beirut time), about a day" in text
    assert "nothing you need to do on your laptop" in text
    assert "Commit and push your changes" in text
    assert "https://github.com/faithtech/lamplight" in text
    assert "your repository stays in FaithTech's GitHub" in text
    assert "choose Board, then Export" in text
    assert "https://miro.com/app/board/abc=/" in text
    assert "Your team page shows what happens next" in text
    # Nothing the close policy would do is promised while it is turned off.
    for unbuilt in ("move it to their own GitHub", "14 days", "download", "delete", "remove"):
        assert unbuilt not in text, unbuilt
        assert mail.html is not None
        assert unbuilt not in mail.html, unbuilt
    assert "https://pathcreators.example/teams/00000000-0000-0000-0000-000000000007" in text
    assert mail.html is not None
    assert 'href="https://github.com/faithtech/lamplight"' in mail.html
    for avoid in ("token", "quota", "deploy", "namespace", "!", "Oops", "window"):
        assert avoid not in text, avoid


def test_the_last_hour_reminder_and_missing_links() -> None:
    mail = _render(1, name="Dan <b>")
    assert mail.subject == "1 hour left: AI access for Build Night Beirut ends at 10:00 pm"
    assert mail.text.startswith("Hello Dan <b>,\n\nAbout an hour left.")
    assert "It's here" not in mail.text
    assert "miro.com" not in mail.text
    assert mail.html is not None
    assert "Dan &lt;b&gt;" in mail.html


def test_the_close_policy_block_appears_once_e13s2_switches_it_on() -> None:
    policy = ClosePolicySettings(
        close_policy_enabled=True, close_policy_app_keep_days=0, close_policy_repo_transfer_days=7
    )
    mail = _render(24, policy)
    assert "move it to their own GitHub account within 7 days" in mail.text
    assert "We remove it when the event closes." in mail.text
    assert "download of your app's database" in mail.text
    assert "We delete the database 30 days after the event." in mail.text
    assert mail.html is not None
    assert "within 7 days" in mail.html
    on = _render(24, ClosePolicySettings(close_policy_enabled=True))
    assert "It stays online for 14 days after the event" in on.text
    # E13.S2's engine applies the policy, so it is on by default, with D-10's periods.
    default = _render(24)
    assert "move it to their own GitHub account within 30 days" in default.text
    assert "It stays online for 14 days after the event" in default.text
    assert "We delete the database 30 days after the event." in default.text
