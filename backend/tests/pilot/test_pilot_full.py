"""The pilot's full run (E15.S2.T2): Lamplight at "Pilot Build Night", from registration to the
close policy's 30-day timers, with real processes, the real Creator and the real Claude Code
(``full.py``), then every collector and the results files.

Opt-in (it takes a few minutes and needs ``go`` and ``claude``)::

    cd backend
    PC_PILOT_FULL=1 PC_PILOT_RESULTS_DIR=../docs/pilot/results \\
      PC_PILOT_INSTALLERS=../.run/pilot/installers.json \\
      uv run pytest tests/pilot/test_pilot_full.py -v -s

``PC_PILOT_INSTALLERS`` is the output of ``tests/pilot/time_installers.sh`` (the two installers
timed on their stand-in devices); without it M-2 covers Creator's sign-in to the first reply only.

With ``PATHCREATORS_TEST_KUBECONFIG`` (and the ``PC_STAGING_*`` variables) pointing at a k3d
local-staging stand-in, Daniel's deploys and the broken-build incident run on it
(``deploy_phase.py``); without, that incident is recorded as not injected.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from pathcreators.deployments.oidc import set_verifier
from pathcreators.integrations.miro import set_team_boards
from pathcreators.integrations.miro.boards import TeamBoards
from pathcreators.integrations.miro.client import MiroClient
from pathcreators.settings import get_settings
from tests.db._alerts_support import auth
from tests.db._auth_support import AuthHarness
from tests.db.deploy.conftest import KUBECONFIG, cluster
from tests.db.test_team_close_demo import teams_admin_url
from tests.db.test_team_repository import _no_local_orchestrator, gh, quiet_outbox
from tests.db.test_teams_api import People
from tests.fakes.actions import FakeActionsOidc
from tests.fakes.github import FakeGitHub
from tests.fakes.miro import running_fake_miro
from tests.pilot import full, journey
from tests.pilot.journey import collect_results
from tests.pilot.report import write
from tests.pilot.timeline import Timeline, parse

__all__ = ["_no_local_orchestrator", "auth", "cluster", "gh", "quiet_outbox", "teams_admin_url"]

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(
        not os.environ.get("PC_PILOT_FULL") or full.CLAUDE is None or full.GO is None,
        reason="the full pilot run is opt-in (PC_PILOT_FULL=1) and needs go and claude",
    ),
]


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


@pytest.fixture
def deploy_cluster(request: pytest.FixtureRequest) -> Any:
    return request.getfixturevalue("cluster") if KUBECONFIG else None


def add_installers(timeline: Timeline, path: str | None) -> None:
    """M-2 starts when the builder starts the installer. The installers ran on their stand-in
    devices (``time_installers.sh``); each install's start moves back by its measured time."""
    if not path or not Path(path).exists():
        timeline.notes["installers"] = "not timed in this run"
        return
    measured = json.loads(Path(path).read_text())
    timeline.notes["installers"] = measured
    for install in timeline.installs:
        got = measured.get(install.persona)
        if not got:
            continue
        start = parse(install.started_at)
        assert start is not None
        seconds = float(got["seconds"])
        install.steps["installer_started"] = (start - timedelta(seconds=seconds)).isoformat()
        install.steps["installer_seconds"] = str(seconds)
        install.steps["creator_started"] = install.started_at
        install.started_at = install.steps["installer_started"]
        install.method = f"{got['device']} ({seconds:.1f} s), then " + install.method


async def test_full_pilot_run(
    auth: AuthHarness,
    people: People,
    gh: FakeGitHub,
    teams_admin_url: str,
    migrated_database_url: str,
    app_database_url: str,
    isolated_settings: Path,
    deploy_cluster: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stack = await asyncio.to_thread(full.build_stack, tmp_path / "stack")
    env = {
        "PATHCREATORS_QUOTA_CACHE_SECONDS": "0",
        "PATHCREATORS_BUILDER_TOKEN_CACHE_SECONDS": "0",
        "PATHCREATORS_DEVICE_POLL_INTERVAL_SECONDS": "1",
        "PATHCREATORS_GITHUB_WEBHOOK_SECRET": gh.webhook_secret,
        "PATHCREATORS_GITHUB_ORG": gh.org,
        "PATHCREATORS_TEAM_CLOSE_DUMP_DIR": str(tmp_path / "dumps"),
        "PATHCREATORS_GATEWAY_PUBLIC_URL": stack.gateway,
        "PATHCREATORS_GATEWAY_ANTHROPIC_API_HOSTS": "api.anthropic.com,127.0.0.1",
        "PATHCREATORS_AUTH_PUBLIC_BASE_URL": stack.api,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    oidc = None
    if deploy_cluster is not None:
        oidc = FakeActionsOidc().start()
        monkeypatch.setenv("PATHCREATORS_DEPLOYMENTS_OIDC_ISSUER", oidc.issuer)
        set_verifier(None)
    get_settings.cache_clear()

    keep = os.environ.get("PC_PILOT_RESULTS_DIR")
    run_id = "pilot-" + datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    timeline = Timeline(run_id=run_id, mode="compressed-stack")
    full.start_backing_processes(stack, isolated_settings)
    try:
        with running_fake_miro() as miro:
            boards = TeamBoards(MiroClient(token=miro.token, api_url=miro.api_url), miro.settings())
            set_team_boards(boards)
            world = full.FullWorld(
                auth=auth,
                people=people,
                gh=gh,
                app_database_url=app_database_url,
                owner_url=migrated_database_url,
                teams_admin_url=teams_admin_url,
                work=tmp_path,
                timeline=timeline,
                stack=stack,
                secrets_dir=isolated_settings,
                miro=miro,
                cluster=deploy_cluster,
                oidc=oidc,
            )
            try:
                async with full.serve_api(auth.asgi, stack.api_port):
                    as_of = await run(world, isolated_settings, app_database_url)
            finally:
                set_team_boards(None)
                await boards.client.aclose()
    finally:
        stack.stop_all()
        if oidc is not None:
            oidc.stop()
            set_verifier(None)

    add_installers(timeline, os.environ.get("PC_PILOT_INSTALLERS"))
    timeline.notes["claude_code_sessions"] = world.sessions
    results = await collect_results(world, as_of)
    out_dir = Path(keep) if keep else tmp_path / "results"
    json_path, _ = write(out_dir, run_id, results, timeline)
    saved = json_path.read_text()
    assert full.secret_free(saved, world), "a pool key reached the results"

    by_id = {r.id: r for r in results}
    for metric in ("M-1", "M-3", "M-4", "M-5", "M-7", "M-8", "M-9"):
        assert by_id[metric].passed is True, (metric, by_id[metric].display, by_id[metric].evidence)
    assert by_id["M-2"].passed is True, by_id["M-2"].evidence
    assert by_id["M-6"].passed is None
    assert [s for s in timeline.steps if s.ok is False] == []
    kinds = {i.kind: i for i in timeline.incidents}
    for kind in ("upstream_outage", "quota_exhaustion", "token_sharing", "help_request"):
        assert kinds[kind].detected_at, kind
        assert kinds[kind].resolved_at, kind
    if deploy_cluster is not None:
        assert kinds["broken_build"].resolved_at


async def run(world: full.FullWorld, secrets_dir: Path, app_database_url: str) -> Any:
    out, tl = world.out, world.timeline
    await journey.build_orchestrator(world)
    await full.setup_platform(world)
    await journey.register_team(world)
    await journey.fill_intake(world)
    await full.runbook_gate_before(world)
    await journey.approve(world)
    await full.grace_and_the_board(world)
    await journey.environments(world)
    out("registration → intake → approval → board → environment → repository: done")
    await journey.start_event(world)
    try:
        await asyncio.to_thread(full.start_gateway, world.s, secrets_dir, app_database_url)
        await full.install_and_first_session(world)
        out("both builders: creator login, setup, first Claude Code reply")
        await full.build_night(world)
        await full.incident_upstream_outage(world)
        await full.incident_quota_exhaustion(world)
        await full.incident_token_sharing(world)
        await full.incident_help_request(world)
        await full.runbook_gate_remove_member(world)
        if world.cluster is not None:
            from tests.pilot.deploy_phase import deploys_and_broken_build

            await deploys_and_broken_build(world)
        else:
            incident = tl.incident("broken_build")
            incident.skipped = "no cluster (PATHCREATORS_TEST_KUBECONFIG not set)"
        out("build night and incidents: done")
        await full.close_event(world)
        # SIGTERM: the gateway flushes its last usage records before it exits.
        await asyncio.to_thread(world.s.stop, "gateway")
        tl.egress.extend(full.egress_seen(world))
        as_of = await journey.close_policy(world)
        tl.notes["namespace_removed"] = await journey.namespace_gone(world)
        out("close and the close policy's timers: done")
    finally:
        # This run's upstreams point at ports that are gone after it: never leave them on.
        await world.sql(
            "UPDATE upstreams SET enabled = false WHERE name = ANY(:n)",
            n=list(world.s.upstream_ports),
        )
        if world.disabled_upstreams:
            await world.sql(
                "UPDATE upstreams SET enabled = true WHERE name = ANY(:n)",
                n=world.disabled_upstreams,
            )
    tl.ended_at = datetime.now(UTC).isoformat()
    return as_of
