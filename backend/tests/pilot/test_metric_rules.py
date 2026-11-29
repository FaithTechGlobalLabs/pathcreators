"""The collectors' own rules, without a database: the open window rebuilt from early closes and
extensions, quota limits rebuilt from ``quota.changed`` entries, the verdict, and the timeline
file round trip."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.pilot.metrics import (
    Limits,
    MetricResult,
    UsageRow,
    accepted,
    inside,
    m3_no_other_tools,
    quota_violations,
    window_intervals,
)
from tests.pilot.report import markdown, overall, write
from tests.pilot.timeline import ExternalAccount, Install, Timeline

T0 = datetime(2026, 12, 5, 18, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def test_the_window_is_cut_by_an_early_close_and_reopened_by_an_extension() -> None:
    intervals = window_intervals(
        at(0),
        at(300),
        [("event.window_closed_early", at(100)), ("event.window_extended", at(130))],
    )
    assert intervals == [(at(0), at(100)), (at(130), at(300))]
    assert inside(at(50), intervals)
    assert inside(at(100), intervals)  # the closing second itself
    assert not inside(at(115), intervals)  # closed early, not yet extended
    assert not inside(at(301), intervals)
    assert not inside(at(-1), intervals)


def test_a_final_early_close_ends_the_window_there() -> None:
    assert window_intervals(at(0), at(90), [("event.window_closed_early", at(90))]) == [
        (at(0), at(90))
    ]
    # An extension without an early close before it only moved the end (already in `closes`).
    assert window_intervals(at(0), at(400), [("event.window_extended", at(200))]) == [
        (at(0), at(400))
    ]


def test_accepted_means_forwarded_to_an_upstream() -> None:
    assert accepted("ok")
    assert accepted("upstream_error")  # forwarded, the upstream failed
    assert not accepted("denied:quota_requests")
    assert not accepted("refused:too_large")
    assert not accepted("capacity_busy")


def row(team: uuid.UUID, minutes: float, outcome: str = "ok") -> UsageRow:
    return UsageRow(
        team=team, at=at(minutes), route="/v1/messages", outcome=outcome, tokens=10, micros=5
    )


def test_quota_limits_in_force_are_rebuilt_from_the_audit_log() -> None:
    team = uuid.uuid4()
    # The limit was 10, cut to 2 at minute 1.5 (minute 3 was refused), raised back to 10 at 3.5.
    rows = [row(team, 1), row(team, 2), row(team, 3, "denied:quota_requests")]
    rows += [row(team, 4), row(team, 5)]
    changes = [
        (team, at(1.5), {"request_limit": 10}, {"request_limit": 2}),
        (team, at(3.5), {"request_limit": 2}, {"request_limit": 10}),
    ]
    current = {team: Limits(requests=10, tokens=10_000, micros=10_000)}
    assert quota_violations(rows, current, changes) == []
    # Without the raise, minutes 4 and 5 were accepted over the limit of 2.
    found = quota_violations(rows, {team: Limits(2, 10_000, 10_000)}, changes[:1])
    assert [f["at"] for f in found] == [at(m).isoformat() for m in (4, 5)]
    assert all(f["over"] == ["requests"] for f in found)


def test_refused_requests_never_count_and_never_violate() -> None:
    team = uuid.uuid4()
    rows = [row(team, 1), row(team, 2, "denied:quota_requests"), row(team, 3, "refused:too_large")]
    assert quota_violations(rows, {team: Limits(1, 10_000, 10_000)}, []) == []
    over_tokens = quota_violations(
        [row(team, 1), row(team, 2)], {team: Limits(100, 10, 10_000)}, []
    )
    assert over_tokens == [{"team": str(team), "at": at(2).isoformat(), "over": ["tokens"]}]


def test_m3_counts_only_tools_other_than_ours_and_free_github() -> None:
    tl = Timeline(run_id="x", mode="real", accounts_checked=["maya", "grace"])
    tl.external_accounts.append(ExternalAccount("maya", "GitHub (free)", "repository"))
    assert m3_no_other_tools(tl).passed is True
    tl.external_accounts.append(ExternalAccount("grace", "Figma", "the designs", paid=True))
    result = m3_no_other_tools(tl)
    assert (result.passed, result.value) == (False, 1)
    tl.external_accounts.pop()
    tl.egress.append("api.figma.com")
    assert m3_no_other_tools(tl).passed is False
    assert m3_no_other_tools(None).passed is None  # nobody checked: not measured


def metric(mid: str, passed: bool | None) -> MetricResult:
    return MetricResult(mid, "t", "target", 1, "1", passed, "method")


def test_the_verdict() -> None:
    assert overall([metric("M-1", True), metric("M-6", None)]) == "PASS"
    assert overall([metric("M-1", True), metric("M-2", None)]) == "INCOMPLETE"
    assert overall([metric("M-1", False), metric("M-2", None)]) == "FAIL"


def test_results_files_and_the_timeline_round_trip(tmp_path: Path) -> None:
    tl = Timeline(run_id="unit", mode="compressed-stack")
    tl.milestone("build_start", T0)
    install = Install("maya", "Windows 11", "install.ps1", T0.isoformat(), at(4).isoformat())
    tl.installs.append(install)
    tl.probe("outside_window", "maya", 429, False, "event closed")
    tl.incident("help_request").resolution = "answered | at the desk"
    tl.save(tmp_path / "unit.timeline.json")
    again = Timeline.load(tmp_path / "unit.timeline.json")
    assert again.at("build_start") == T0
    assert again.installs[0].seconds == 240
    assert again.probes[0].status == 429

    json_path, md_path = write(tmp_path / "out", "unit", [metric("M-1", True)], again)
    assert json_path.exists()
    text = md_path.read_text()
    assert "| maya | Windows 11 | install.ps1 | 240.0 |" in text
    assert "answered \\| at the desk" in text  # table cells are escaped
    assert "Verdict: **INCOMPLETE**" not in markdown(
        {"run": "r", "generated_at": "now", "verdict": "PASS", "metrics": [], "timeline": None}
    )
    with pytest.raises(ValueError, match="run id"):
        write(tmp_path, "../escape", [], None)
