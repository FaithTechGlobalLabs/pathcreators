"""E06.S4 rules without a database: the window step's messages, the extend path's validation,
and the invalidation messages (EVT-03, GW-07, GW-08)."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from pathcreators.domain.events.validation import EventDraft, validate
from pathcreators.gateway.access.invalidation import (
    EVERYTHING,
    Invalidation,
    caches_of,
)
from pathcreators.gateway.access.pipeline import (
    AccessDenied,
    Caller,
    DenialKind,
    EventWindow,
    ExpiredToken,
    TokenClaims,
    standard_pipeline,
)
from pathcreators.gateway.access.stub import StubAccess
from pathcreators.gateway.proxy.errors import GatewayError
from pathcreators.gateway.window.source import DbEventWindows
from pathcreators.outbox import DomainEvent

NOW = datetime(2030, 3, 10, 16, 0, tzinfo=UTC)


def _draft(**changes: Any) -> EventDraft:
    base = EventDraft(
        name="Build Night Beirut",
        timezone="Asia/Beirut",
        starts_at=NOW - timedelta(hours=2),
        ends_at=NOW + timedelta(hours=4),
        build_starts_at=NOW - timedelta(hours=1),
        window_opens_at=NOW - timedelta(hours=2),
        window_closes_at=NOW + timedelta(hours=3),
        max_teams=10,
        max_team_size=6,
        quota_ai_tokens=1000,
        quota_ai_requests=100,
        quota_design_requests=10,
        spend_cap_usd=50,
    )
    return dataclasses.replace(base, **changes)


# --- validation (E04.S2's TODO, resolved) ------------------------------------------------------


def test_only_the_extend_path_may_close_after_the_end() -> None:
    saved = _draft()
    late = dataclasses.replace(saved, window_closes_at=saved.ends_at + timedelta(hours=2))
    assert validate(late, NOW, previous=saved)["window_closes_at"] == (
        "AI access has to close by the time the event ends."
    )
    limit = saved.ends_at + timedelta(hours=24)
    assert validate(late, NOW, previous=saved, latest_close=limit) == {}
    too_late = dataclasses.replace(saved, window_closes_at=limit + timedelta(minutes=1))
    problem = validate(too_late, NOW, previous=saved, latest_close=limit)["window_closes_at"]
    assert "at most 24 hours after the event ends" in problem


def test_a_saved_close_is_not_rechecked_by_other_edits() -> None:
    """After an early close (a 10-minute window) or an extension past the end, renaming the
    event still works: the close isn't what changed."""
    for close in (NOW - timedelta(hours=1, minutes=50), NOW + timedelta(hours=6)):
        saved = _draft(window_closes_at=close)
        renamed = dataclasses.replace(saved, name="Build Night Beirut II")
        assert validate(renamed, NOW, previous=saved) == {}
        # A new event with that close is still refused.
        assert "window_closes_at" in validate(saved, NOW)


# --- the window step ---------------------------------------------------------------------------


async def _denial(window: EventWindow, now: datetime) -> AccessDenied:
    stub = StubAccess()
    event_id = uuid.uuid4()
    stub.windows[event_id] = window
    team_id = stub.add_team()
    stub.add_builder("pcb_maya", team_id=team_id, event_id=event_id)
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub)
    with pytest.raises(AccessDenied) as caught:
        await pipeline.authorize(Caller(token="pcb_maya", now=now))
    return caught.value


async def test_not_open_yet_shows_the_opening_time_in_the_event_time_zone() -> None:
    window = EventWindow(
        "Build Night Beirut", NOW + timedelta(hours=2), NOW + timedelta(hours=8), "Asia/Beirut"
    )
    denial = await _denial(window, NOW)
    assert denial.code == "window_not_open"
    assert denial.message == (
        "PathCreators: the build window for Build Night Beirut has not opened yet. It opens "
        "on Sun 10 Mar at 20:00 (Asia/Beirut time)."
    )
    error = GatewayError.from_denial(denial)
    assert (error.status, error.retry) == (429, False)  # shown at once, never retried
    unknown_zone = dataclasses.replace(window, timezone="Mars/Olympus")
    assert "at 18:00 (UTC time)" in (await _denial(unknown_zone, NOW)).message


async def test_closed_window_says_event_closed() -> None:
    window = EventWindow("Build Night Beirut", NOW - timedelta(hours=3), NOW, "Asia/Beirut")
    denial = await _denial(window, NOW)
    assert denial.code == "event_closed"
    assert denial.kind is DenialKind.POLICY
    assert denial.message.startswith("PathCreators: event closed.")


async def test_suspended_builder_and_team_are_refused_politely() -> None:
    stub = StubAccess()
    event_id = stub.add_event()
    team_id = stub.add_team()
    stub.add_builder("pcb_maya", team_id=team_id, event_id=event_id, suspended=True)
    paused_team = stub.add_team(suspended=True)
    stub.add_builder("pcb_lina", team_id=paused_team, event_id=event_id)
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub)
    for token, code, words in (
        ("pcb_maya", "builder_suspended", "your AI access is paused by the event team"),
        ("pcb_lina", "team_suspended", "your team's AI access is paused by the event team"),
    ):
        with pytest.raises(AccessDenied) as caught:
            await pipeline.authorize(Caller(token=token, now=datetime.now(UTC)))
        assert caught.value.code == code
        assert words in caught.value.message
        assert GatewayError.from_denial(caught.value).status == 429


# --- invalidation messages -------------------------------------------------------------------


def test_invalidations_round_trip_and_garbage_means_everything() -> None:
    team, user, event = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for change in (
        Invalidation("event", event_id=event),
        Invalidation("team", team_id=team),
        Invalidation("builder", team_id=team, user_id=user),
        EVERYTHING,
    ):
        assert Invalidation.decode(change.encode()) == change
    for raw in (
        b"not json",
        b'{"scope": "galaxy"}',
        b'{"scope": "team"}',
        b'{"scope": "builder", "team_id": "%s"}' % str(team).encode(),
        b'{"scope": "event", "event_id": "nope"}',
    ):
        assert Invalidation.decode(raw) == EVERYTHING


def test_subscriber_maps_domain_events_to_invalidations() -> None:
    from pathcreators.gateway.access.subscribers import invalidation_for

    team, user, event = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    def domain(type_: str, payload: dict[str, object]) -> DomainEvent:
        return DomainEvent(id=uuid.uuid4(), seq=1, type=type_, payload=payload, occurred_at=NOW)

    assert invalidation_for(domain("event.updated", {"event_id": str(event)})) == Invalidation(
        "event", event_id=event
    )
    assert invalidation_for(
        domain("access.suspended", {"team_id": str(team), "user_id": str(user)})
    ) == Invalidation("builder", team_id=team, user_id=user)
    assert invalidation_for(
        domain("access.restored", {"team_id": str(team), "user_id": None})
    ) == Invalidation("team", team_id=team)
    assert invalidation_for(
        domain("team.member_removed", {"team_id": str(team), "user_id": str(user)})
    ) == Invalidation("team", team_id=team)
    assert invalidation_for(domain("event.updated", {"event_id": "bad"})) == EVERYTHING


async def test_window_cache_forgets_only_what_changed() -> None:
    calls: list[int] = []

    class FakeSession:
        async def __aenter__(self) -> FakeSession:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def execute(self, query: object) -> FakeSession:
            calls.append(1)
            return self

        def one_or_none(self) -> tuple[str, datetime, datetime, str]:
            return ("E", NOW, NOW + timedelta(hours=2), "UTC")

    windows = DbEventWindows(lambda: FakeSession(), ttl_seconds=60)  # type: ignore[arg-type,return-value]
    a, b = uuid.uuid4(), uuid.uuid4()
    await windows.window(a)
    await windows.window(b)
    await windows.window(a)
    assert len(calls) == 2  # cached
    windows.forget_access(Invalidation("event", event_id=a))
    await windows.window(a)
    await windows.window(b)
    assert len(calls) == 3  # only a was looked up again
    windows.forget_access(Invalidation("team", team_id=uuid.uuid4()))
    await windows.window(b)
    assert len(calls) == 3  # a team change doesn't touch windows
    windows.forget_access(EVERYTHING)
    await windows.window(b)
    assert len(calls) == 4


def test_caches_of_finds_every_lookup_behind_the_pipeline() -> None:
    forgotten: list[str] = []

    class TokenCache:
        async def verify(self, token: str) -> None:
            return None

        def forget(self) -> None:
            forgotten.append("tokens")

    stub = StubAccess()
    windows = DbEventWindows(lambda: None, ttl_seconds=60)  # type: ignore[arg-type,return-value]
    pipeline = standard_pipeline(tokens=TokenCache(), builders=stub, teams=stub, windows=windows)
    caches = caches_of(pipeline)
    assert len(caches) == 2  # the token cache (wrapped) and the window source; the stub has none
    for cache in caches:
        cache.forget_access(Invalidation("team", team_id=uuid.uuid4()))
    assert forgotten == []  # a team change leaves token answers alone
    for cache in caches:
        cache.forget_access(Invalidation("event", event_id=uuid.uuid4()))
    assert forgotten == ["tokens"]


def test_a_lookup_that_started_before_an_invalidation_is_not_cached() -> None:
    from pathcreators.gateway.access.cache import VersionedCache

    cache: VersionedCache[str, str] = VersionedCache(60, lambda: 0.0)
    ticket = cache.ticket()  # a slow lookup starts, reading the old answer ...
    cache.drop(keep=lambda key: key != "ev")  # ... the window changes meanwhile ...
    assert cache.put("ev", "old", ticket) == "old"  # ... its caller gets it, the cache doesn't
    assert cache.get("ev") == (False, None)
    cache.put("ev", "new", cache.ticket())
    assert cache.get("ev") == (True, "new")


async def test_the_listener_restarts_after_any_error() -> None:
    import asyncio

    from pathcreators.gateway.access.invalidation import AccessCacheListener

    class Flaky:
        def __init__(self) -> None:
            self.calls = 0

        def pubsub(self) -> object:
            self.calls += 1
            raise ValueError("unexpected")

    redis = Flaky()
    listener = AccessCacheListener(redis, [], retry_seconds=0.01)  # type: ignore[arg-type]
    await listener.start(ready_timeout=0.1)
    await asyncio.sleep(0.1)
    await listener.stop()
    assert redis.calls > 2  # it kept trying instead of dying


def test_token_answers_are_forgotten_per_event() -> None:
    from pathcreators.security.device.lookup import BuilderTokenVerifier

    verifier = BuilderTokenVerifier(lambda: None, b"p" * 32)  # type: ignore[arg-type,return-value]
    far = NOW + timedelta(days=1)
    a, b = uuid.uuid4(), uuid.uuid4()
    for n, event in enumerate((a, b)):
        claims = TokenClaims(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), event)
        verifier._cache[bytes([n])] = (1e12, far, claims)
    verifier.forget_access(Invalidation("event", event_id=a))
    assert [c.event_id for _, _, c in verifier._cache.values()] == [b]
    verifier.forget_access(Invalidation("team", team_id=uuid.uuid4()))
    assert len(verifier._cache) == 1
    verifier.forget_access(EVERYTHING)
    assert verifier._cache == {}


async def test_an_expired_token_is_event_closed_and_a_bad_one_is_401() -> None:
    claims = TokenClaims(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4())

    class Tokens:
        async def verify(self, token: str) -> TokenClaims | ExpiredToken | None:
            return ExpiredToken(claims, "Build Night Beirut") if token == "pcb_old" else None

    stub = StubAccess()
    pipeline = standard_pipeline(tokens=Tokens(), builders=stub, teams=stub, windows=stub)
    with pytest.raises(AccessDenied) as closed:
        await pipeline.authorize(Caller(token="pcb_old", now=NOW))
    error = GatewayError.from_denial(closed.value)
    assert (error.status, error.retry, error.code) == (429, False, "event_closed")
    assert "event closed. The build window for Build Night Beirut has ended" in error.message
    with pytest.raises(AccessDenied) as bad:
        await pipeline.authorize(Caller(token="pcb_unknown", now=NOW))
    assert GatewayError.from_denial(bad.value).status == 401
