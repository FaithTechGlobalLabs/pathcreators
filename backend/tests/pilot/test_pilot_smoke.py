"""The pilot's smoke run (E15.S2.T1): the whole persona journey in compressed time, in process,
then every collector, then the results files. Proves the harness and the collectors before
the full run (T2) on the stack and local staging.

    cd backend && uv run pytest tests/pilot/test_pilot_smoke.py -v -s

Set ``PC_PILOT_RESULTS_DIR=../docs/pilot/results`` to keep the files as a recorded run;
otherwise they go to the test's temporary folder.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pathcreators.settings import get_settings
from tests.db._alerts_support import auth
from tests.db._auth_support import AuthHarness
from tests.db.test_team_close_demo import teams_admin_url
from tests.db.test_team_repository import _no_local_orchestrator, gh, quiet_outbox
from tests.db.test_teams_api import People
from tests.fakes.github import FakeGitHub
from tests.pilot.journey import PilotWorld, collect_results, run_compressed_pilot
from tests.pilot.report import write
from tests.pilot.timeline import Timeline

__all__ = ["_no_local_orchestrator", "auth", "gh", "quiet_outbox", "teams_admin_url"]

pytestmark = pytest.mark.db


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


async def test_smoke_run_records_m1_to_m9(
    auth: AuthHarness,
    people: People,
    gh: FakeGitHub,
    teams_admin_url: str,
    migrated_database_url: str,
    app_database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Changes reach the gateway at once (no 10 s caches): quota changes and the sign-out.
    monkeypatch.setenv("PATHCREATORS_QUOTA_CACHE_SECONDS", "0")
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS", "0")
    # `creator login` polls every second instead of five (the harness waits in real time).
    monkeypatch.setenv("PATHCREATORS_DEVICE_POLL_INTERVAL_SECONDS", "1")
    monkeypatch.setenv("PATHCREATORS_GITHUB_WEBHOOK_SECRET", gh.webhook_secret)
    monkeypatch.setenv("PATHCREATORS_GITHUB_ORG", gh.org)
    monkeypatch.setenv("PATHCREATORS_TEAM_CLOSE_DUMP_DIR", str(tmp_path / "dumps"))
    get_settings.cache_clear()

    keep = os.environ.get("PC_PILOT_RESULTS_DIR")
    run_id = "smoke-" + datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    timeline = Timeline(run_id=run_id, mode="compressed-in-process")
    world = PilotWorld(
        auth=auth,
        people=people,
        gh=gh,
        app_database_url=app_database_url,
        owner_url=migrated_database_url,
        teams_admin_url=teams_admin_url,
        work=tmp_path,
        timeline=timeline,
    )
    as_of = await run_compressed_pilot(world)
    results = await collect_results(world, as_of)
    out_dir = Path(keep) if keep else tmp_path / "results"
    json_path, md_path = write(out_dir, run_id, results, timeline)

    by_id = {r.id: r for r in results}
    assert list(by_id) == [f"M-{n}" for n in range(1, 10)]
    for metric in ("M-1", "M-2", "M-3", "M-4", "M-5", "M-7", "M-8", "M-9"):
        assert by_id[metric].passed is True, (metric, by_id[metric].display, by_id[metric].evidence)
    assert by_id["M-6"].passed is None  # tracked: no target until after the pilot

    # The collectors saw what the journey did, not just empty tables.
    assert by_id["M-1"].display == "2/2 (100.0%)"
    assert {i["persona"] for i in by_id["M-2"].evidence["installs"]} == {"maya", "daniel"}
    assert set(by_id["M-2"].evidence["server_side_seconds"]) == {"Maya Haddad", "Daniel Mansour"}
    assert by_id["M-3"].evidence["checked"] == ["lena", "maya", "daniel", "grace"]
    assert by_id["M-3"].evidence["egress_hosts"] == []
    m5 = by_id["M-5"].evidence
    assert m5["requests"] > 10
    assert {p["kind"] for p in m5["probes"]} == {"over_quota", "outside_window"}
    # Denials happen before a request is tied to a team, so they are not usage records: the
    # probes are the evidence that both rules held (quota reached, window closed).
    assert all(p["status"] == 429 and not p["accepted"] for p in m5["probes"]), m5["probes"]
    upstreams = {u["upstream"]: u for u in by_id["M-6"].evidence["upstreams"]}
    assert len(upstreams) == 2  # the primary and, during the outage, the fallback
    assert any(u["failed_over_to_here"] > 0 for u in upstreams.values())
    assert by_id["M-8"].evidence["teams"]["Lamplight"]["no_github_username"] == ["Grace Nasser"]
    steps = {s["step"]: s for s in by_id["M-9"].evidence["teams"][0]["steps"]}
    assert {"repo_archive", "repo_transfer", "database_dump", "app_remove", "database_drop"} <= set(
        steps
    )
    assert all(s["due_yet"] for s in steps.values())
    assert world.timeline.notes["namespace_removed"] is True

    # Both files are written and agree.
    saved = json.loads(json_path.read_text())
    assert saved["verdict"] == "PASS"
    assert [m["id"] for m in saved["metrics"]] == list(by_id)
    summary = md_path.read_text()
    for metric in by_id:
        assert f"**{metric}**" in summary
    kinds = {i["kind"] for i in saved["timeline"]["incidents"]}
    assert kinds == {
        "upstream_outage",
        "quota_exhaustion",
        "token_sharing",
        "help_request",
        "broken_build",
    }
