"""Event validation rules and the capacity estimate (E04.S2.T1, T3), without a database."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from pathcreators.domain.events.capacity import (
    CapacityCheck,
    CapacityEstimate,
    CheckStatus,
    EstimateStatus,
    EventLoad,
    Measure,
    Service,
    SettingsCapacityProvider,
    UpstreamCapacity,
    estimate,
)
from pathcreators.domain.events.schemas import EventPatch
from pathcreators.domain.events.settings import EventSettings, is_timezone
from pathcreators.domain.events.validation import EventDraft, validate
from pathcreators.settings import get_settings

NOW = datetime(2030, 3, 1, 12, tzinfo=UTC)
START = datetime(2030, 3, 10, 18, tzinfo=UTC)


def draft(**changes: object) -> EventDraft:
    base = EventDraft(
        name="Build Night Beirut",
        timezone="Asia/Beirut",
        starts_at=START,
        ends_at=START + timedelta(hours=6),
        build_starts_at=START + timedelta(minutes=30),
        window_opens_at=START,
        window_closes_at=START + timedelta(hours=5, minutes=30),
        max_teams=10,
        max_team_size=6,
        quota_ai_tokens=2_000_000,
        quota_ai_requests=2_000,
        quota_design_requests=200,
        spend_cap_usd=50,
    )
    return dataclasses.replace(base, **changes)  # type: ignore[arg-type]


def test_a_good_event_passes() -> None:
    assert validate(draft(), NOW) == {}


def test_ai_access_may_open_before_the_event_for_setup() -> None:
    assert validate(draft(window_opens_at=START - timedelta(days=2)), NOW) == {}
    problems = validate(draft(window_opens_at=START - timedelta(days=8)), NOW)
    assert problems == {
        "window_opens_at": "AI access can open at most 7 days before the event starts."
    }


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"ends_at": START}, "ends_at"),
        ({"ends_at": START + timedelta(days=32)}, "ends_at"),
        ({"build_starts_at": START - timedelta(minutes=1)}, "build_starts_at"),
        ({"build_starts_at": START + timedelta(hours=6)}, "build_starts_at"),
        ({"window_opens_at": START + timedelta(hours=1)}, "window_opens_at"),
        ({"window_opens_at": NOW - timedelta(seconds=1)}, "window_opens_at"),
        ({"window_closes_at": START}, "window_closes_at"),
        ({"window_closes_at": START + timedelta(minutes=30)}, "window_closes_at"),
        ({"window_closes_at": START + timedelta(minutes=59)}, "window_closes_at"),
        ({"timezone": "Beirut"}, "timezone"),
        ({"window_closes_at": START + timedelta(hours=7)}, "window_closes_at"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 121}, "name"),
        ({"max_teams": 0}, "max_teams"),
        ({"max_teams": 1001}, "max_teams"),
        ({"max_team_size": 21}, "max_team_size"),
        ({"quota_ai_tokens": -1}, "default_quotas.ai_tokens"),
        ({"quota_ai_requests": -1}, "default_quotas.ai_requests"),
        ({"quota_design_requests": 1_000_001}, "default_quotas.design_requests"),
        ({"spend_cap_usd": 0}, "spend_cap_usd"),
    ],
)
def test_each_rule_names_its_field(changes: dict[str, object], field: str) -> None:
    problems = validate(draft(**changes), NOW)
    assert field in problems
    assert problems[field].endswith(".")


def test_ai_access_lasts_at_least_an_hour() -> None:
    problems = validate(
        draft(
            window_opens_at=START + timedelta(minutes=30),
            window_closes_at=START + timedelta(minutes=80),
        ),
        NOW,
    )
    assert problems == {"window_closes_at": "AI access has to stay open for at least 1 hour."}


def test_an_unchanged_opening_time_is_not_checked_against_the_clock() -> None:
    opened = draft()
    later = START + timedelta(hours=1)  # AI access opened an hour ago
    assert "window_opens_at" in validate(opened, later)
    assert validate(dataclasses.replace(opened, max_teams=12), later, previous=opened) == {}
    moved = dataclasses.replace(opened, window_opens_at=START + timedelta(minutes=10))
    assert validate(moved, later, previous=opened) == {
        "window_opens_at": "AI access has to open in the future."
    }


def test_every_problem_is_reported_at_once() -> None:
    problems = validate(draft(max_teams=0, max_team_size=0, spend_cap_usd=0), NOW)
    assert set(problems) == {"max_teams", "max_team_size", "spend_cap_usd"}


def test_patch_maps_quotas_to_draft_fields() -> None:
    patch = EventPatch.model_validate({"max_teams": 5, "default_quotas": {"ai_tokens": 9}})
    assert patch.changes() == {"max_teams": 5, "quota_ai_tokens": 9}
    assert EventPatch.model_validate({"name": None}).changes() == {}


# --- capacity ----------------------------------------------------------------------------

LOAD = EventLoad(
    max_teams=50,
    max_team_size=6,
    quota_ai_tokens=1_000_000,
    quota_ai_requests=1_000,
    quota_design_requests=100,
    window_hours=5.0,
)
ROOMY = UpstreamCapacity(
    ai_tokens_per_hour=10_000_000,
    ai_requests_per_hour=10_000,
    ai_concurrent_builders=300,
    design_requests_per_hour=1_000,
)


T = Measure.TOKENS_PER_HOUR
R = Measure.REQUESTS_PER_HOUR
B = Measure.CONCURRENT_BUILDERS


def _checks(result: CapacityEstimate) -> dict[tuple[Service, Measure], CapacityCheck]:
    return {(c.service, c.measure): c for c in result.checks}


def test_the_estimate_spreads_quotas_over_the_window_and_counts_builders() -> None:
    result = estimate(LOAD, ROOMY)
    assert result.status is EstimateStatus.OK
    checks = _checks(result)
    # 50 teams x 1M tokens over 5 hours = 10M an hour: exactly enough.
    assert checks[(Service.AI, T)].expected == 10_000_000
    assert checks[(Service.AI, T)].status is CheckStatus.OK
    assert checks[(Service.AI, R)].expected == 10_000
    assert checks[(Service.AI, B)].expected == 300
    assert checks[(Service.DESIGN, R)].expected == 1_000
    assert checks[(Service.DESIGN, R)].percent == 100


def test_the_peak_factor_scales_volume_but_not_builders() -> None:
    checks = _checks(estimate(LOAD, ROOMY, peak=2.0))
    assert checks[(Service.AI, T)].expected == 20_000_000
    assert checks[(Service.AI, T)].status is CheckStatus.OVER
    assert checks[(Service.AI, B)].expected == 300
    assert checks[(Service.AI, B)].status is CheckStatus.OK


def test_an_oversized_team_limit_warns_for_each_upstream() -> None:
    result = estimate(dataclasses.replace(LOAD, max_teams=51), ROOMY)
    assert result.status is EstimateStatus.WARNING
    assert {(c.service, c.measure) for c in result.over} == {
        (Service.AI, T),
        (Service.AI, R),
        (Service.AI, B),
        (Service.DESIGN, R),
    }
    assert _checks(result)[(Service.AI, B)].percent == 102


def test_overlapping_events_are_added_up() -> None:
    other = dataclasses.replace(LOAD, max_teams=10, quota_design_requests=0)
    result = estimate(LOAD, ROOMY, overlapping=[other])
    checks = _checks(result)
    assert result.overlapping_events == 1
    assert checks[(Service.AI, B)].expected == 360
    assert checks[(Service.AI, T)].expected == 12_000_000
    assert checks[(Service.DESIGN, R)].expected == 1_000  # the other event has no design
    assert result.status is EstimateStatus.WARNING


def test_zero_capacity_is_no_capacity_not_a_crash() -> None:
    result = estimate(LOAD, UpstreamCapacity(0, 0, 0, 0))
    assert result.status is EstimateStatus.WARNING
    assert {c.status for c in result.checks} == {CheckStatus.NO_CAPACITY}
    assert {c.percent for c in result.checks} == {None}
    assert len(result.over) == 4
    negative = estimate(LOAD, UpstreamCapacity(-5, None, None, None))
    assert _checks(negative)[(Service.AI, T)].status is CheckStatus.NO_CAPACITY


def test_a_tiny_window_never_divides_by_zero() -> None:
    result = estimate(dataclasses.replace(LOAD, window_hours=0.0), ROOMY)
    assert _checks(result)[(Service.AI, T)].expected == 50_000_000  # floored at 1 hour


def test_missing_capacity_is_unknown_not_ok() -> None:
    result = estimate(LOAD, UpstreamCapacity(ai_concurrent_builders=300))
    assert result.status is EstimateStatus.UNKNOWN
    statuses = {(c.service, c.measure): c.status for c in result.checks}
    assert statuses[(Service.AI, B)] is CheckStatus.OK
    assert statuses[(Service.AI, T)] is CheckStatus.UNKNOWN


def test_over_beats_unknown() -> None:
    result = estimate(LOAD, UpstreamCapacity(ai_concurrent_builders=10))
    assert result.status is EstimateStatus.WARNING


def test_a_switched_off_service_is_not_checked() -> None:
    off = dataclasses.replace(LOAD, quota_design_requests=0, quota_ai_tokens=0, quota_ai_requests=0)
    assert estimate(off, ROOMY).checks == ()
    assert estimate(off, ROOMY).status is EstimateStatus.OK


def test_peak_factor_and_default_zone_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings(EventSettings).capacity_peak_factor == 2.0
    assert get_settings(EventSettings).events_default_timezone == "UTC"
    monkeypatch.setenv("PATHCREATORS_CAPACITY_PEAK_FACTOR", "1.5")
    monkeypatch.setenv("PATHCREATORS_EVENTS_DEFAULT_TIMEZONE", "Asia/Beirut")
    get_settings.cache_clear()
    assert get_settings(EventSettings).capacity_peak_factor == 1.5
    assert get_settings(EventSettings).events_default_timezone == "Asia/Beirut"
    monkeypatch.setenv("PATHCREATORS_EVENTS_DEFAULT_TIMEZONE", "Beirut Time")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="IANA"):
        get_settings(EventSettings)


@pytest.mark.parametrize(
    ("name", "ok"),
    [("UTC", True), ("Asia/Beirut", True), ("Nowhere/Land", False), ("../etc/passwd", False)],
)
def test_time_zone_names(name: str, ok: bool) -> None:
    assert is_timezone(name) is ok


async def test_settings_provider_reads_documented_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PATHCREATORS_CAPACITY_AI_TOKENS_PER_HOUR", "123")
    monkeypatch.setenv("PATHCREATORS_CAPACITY_AI_REQUESTS_PER_HOUR", "45")
    monkeypatch.setenv("PATHCREATORS_CAPACITY_AI_CONCURRENT_BUILDERS", "6")
    monkeypatch.setenv("PATHCREATORS_CAPACITY_DESIGN_REQUESTS_PER_HOUR", "7")
    get_settings.cache_clear()
    capacity = await SettingsCapacityProvider().upstream_capacity(None)  # type: ignore[arg-type]
    assert capacity == UpstreamCapacity(123, 45, 6, 7, source="settings")


async def test_settings_provider_defaults_to_unknown() -> None:
    capacity = await SettingsCapacityProvider().upstream_capacity(None)  # type: ignore[arg-type]
    assert capacity == UpstreamCapacity(source="settings")
