"""Deploy records and the team page's deploy status, through the HTTP API on a real database
(E07.S4: GIT-07, HOST-02, ADR-014). The callback is authenticated with tokens from the fake
GitHub Actions token service (``tests/fakes/actions``), verified over HTTP like GitHub's."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import update

from pathcreators.deployments.models import Deployment
from pathcreators.deployments.oidc import set_verifier
from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import TeamRepository
from tests.db._auth_support import AuthHarness
from tests.db.test_teams_api import People, _db, auth, make_event, people, register, send
from tests.fakes.actions import FakeActionsOidc, RunClaims

__all__ = ["auth", "people"]

AUD = "pathcreators-deploy"
URL = "https://lumen.bn1.apps.example.org"
LEADER = "lena.leader@example.org"
OTHER = "omar.other@example.org"


@pytest.fixture
def oidc(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeActionsOidc]:
    fake = FakeActionsOidc().start()
    monkeypatch.setenv("PATHCREATORS_DEPLOYMENTS_OIDC_ISSUER", fake.issuer)
    monkeypatch.setenv("PATHCREATORS_GITHUB_ORG", "faithtech-sandbox")
    get_settings.cache_clear()
    set_verifier(None)
    yield fake
    fake.stop()
    get_settings.cache_clear()


async def team_with_repo(
    auth: AuthHarness, people: People, *, repo_id: int, app_url: str | None = URL
) -> tuple[str, AuthHarness]:
    event_id = await make_event(auth, name="BN1")
    leader = await people(LEADER)
    team_id = (await register(leader, event_id, "Lumen"))["id"]
    async with (await _db(auth)).session() as db:
        db.add(
            TeamRepository(
                team_id=uuid.UUID(team_id),
                event_id=uuid.UUID(event_id),
                name=f"bn1-lumen-{repo_id}",
                github_id=repo_id,
                full_name=f"faithtech-sandbox/bn1-lumen-{repo_id}",
                requested_at=datetime.now(UTC),
            )
        )
        db.add(
            TeamEnvironment(
                team_id=uuid.UUID(team_id),
                event_id=uuid.UUID(event_id),
                state="ready",
                namespace=f"team-bn1-lumen-{uuid.UUID(team_id).hex}",
                database_name=f"t_bn1_lumen_{uuid.UUID(team_id).hex}",
                app_url=app_url,
            )
        )
        await db.commit()
    return team_id, leader


def run(repo_id: int, run_id: int, sha: str = "c0ffee" + "0" * 34, **kw: Any) -> RunClaims:
    return RunClaims(
        repository=f"faithtech-sandbox/bn1-lumen-{repo_id}",
        repository_id=repo_id,
        sha=sha,
        run_id=run_id,
        **kw,
    )


async def report(
    auth: AuthHarness, token: str | None, status: str, message: str | None = None
) -> Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body: dict[str, Any] = {"status": status}
    if message:
        body["message"] = message
    return await auth.client.post("/api/deployments/report", json=body, headers=headers)


async def page(client: AuthHarness, team_id: str) -> dict[str, Any]:
    response = await send(client, "GET", f"/api/deployments/teams/{team_id}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_demo_a_deploy_is_recorded_and_the_team_page_shows_it(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, leader = await team_with_repo(auth, people, repo_id=4101)
    assert (await page(leader, team_id))["state"] == "never_deployed"

    r = run(4101, 900)
    started = await report(auth, oidc.sign(r, AUD), "started")
    assert started.status_code == 202, started.text
    view = await page(leader, team_id)
    assert view["state"] == "deploying"
    assert view["latest"]["status"] == "in_progress"
    assert view["live"] is None

    done = await report(auth, oidc.sign(r, AUD), "succeeded")
    assert done.status_code == 202, done.text
    assert done.json()["deployment_id"] == started.json()["deployment_id"]
    view = await page(leader, team_id)
    assert view["state"] == "live"
    assert view["app_url"] == URL
    latest = view["latest"]
    assert latest == view["live"]
    assert latest["commit_sha"] == r.sha
    assert latest["short_sha"] == r.sha[:7]
    assert latest["status"] == "succeeded"
    assert latest["finished_at"] is not None
    assert latest["actor"] == "octo-pcdemo-x9"
    assert latest["log_url"] == (
        "https://github.com/faithtech-sandbox/bn1-lumen-4101/actions/runs/900/attempts/1"
    )


async def test_a_failed_deploy_keeps_the_last_good_one_live(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, leader = await team_with_repo(auth, people, repo_id=4102)
    good, bad = run(4102, 1, sha="a" * 40), run(4102, 2, sha="b" * 40)
    for status in ("started", "succeeded"):
        await report(auth, oidc.sign(good, AUD), status)
    await report(auth, oidc.sign(bad, AUD), "started")
    await report(auth, oidc.sign(bad, AUD), "failed", "cancelled")
    view = await page(leader, team_id)
    assert view["state"] == "failed"
    assert view["latest"]["commit_sha"] == "b" * 40
    assert view["latest"]["message"] == "cancelled"
    assert view["live"]["commit_sha"] == "a" * 40
    assert [d["commit_sha"][0] for d in view["recent"]] == ["b", "a"]


async def test_reports_are_idempotent_and_never_go_backwards(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, leader = await team_with_repo(auth, people, repo_id=4103)
    r = run(4103, 5)
    # The start report got lost: the end report still makes the record.
    assert (await report(auth, oidc.sign(r, AUD), "succeeded")).status_code == 202
    # A late start, a repeat and a contradicting end change nothing.
    for status in ("started", "succeeded", "failed"):
        assert (await report(auth, oidc.sign(r, AUD), status)).status_code == 202
    view = await page(leader, team_id)
    assert [d["status"] for d in view["recent"]] == ["succeeded"]
    # A re-run of the same workflow run is a new attempt, a new record.
    again = run(4103, 5, run_attempt=2)
    await report(auth, oidc.sign(again, AUD), "started")
    view = await page(leader, team_id)
    assert [d["status"] for d in view["recent"]] == ["in_progress", "succeeded"]


async def test_a_deploy_that_never_finishes_shows_as_stalled(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, leader = await team_with_repo(auth, people, repo_id=4104)
    await report(auth, oidc.sign(run(4104, 1), AUD), "started")
    async with (await _db(auth)).session() as db:
        await db.execute(
            update(Deployment)
            .where(Deployment.team_id == uuid.UUID(team_id))
            .values(started_at=datetime.now(UTC) - timedelta(hours=1))
        )
        await db.commit()
    view = await page(leader, team_id)
    assert view["latest"]["status"] == "stalled"
    assert view["state"] == "failed"


async def test_only_verified_runs_of_team_repositories_may_report(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, leader = await team_with_repo(auth, people, repo_id=4105)
    r = run(4105, 1)

    async def refused(token: str | None, status: int, code: str) -> None:
        response = await report(auth, token, "succeeded")
        assert response.status_code == status, response.text
        assert response.json()["detail"]["code"] == code

    await refused(None, 401, "missing_token")
    await refused("not-a-jwt", 401, "invalid_token")
    await refused(oidc.sign(r, "another-audience"), 401, "invalid_token")
    await refused(oidc.sign(r, AUD, ref="refs/heads/experiment"), 401, "invalid_token")
    stranger = FakeActionsOidc()  # a key GitHub never published
    await refused(stranger.sign(r, AUD, issuer=oidc.issuer), 401, "invalid_token")
    await refused(oidc.sign(run(999_999, 1), AUD), 403, "unknown_repository")
    other_org = RunClaims(
        repository="someone-else/bn1-lumen-4105", repository_id=4105, sha="d" * 40, run_id=3
    )
    await refused(oidc.sign(other_org, AUD), 403, "unknown_repository")
    # The body carries only the status: no smuggling of commits or teams.
    response = await auth.client.post(
        "/api/deployments/report",
        json={"status": "succeeded", "commit_sha": "e" * 40},
        headers={"Authorization": f"Bearer {oidc.sign(r, AUD)}"},
    )
    assert response.status_code == 422
    assert (await page(leader, team_id))["recent"] == []


async def test_a_token_works_once(auth: AuthHarness, people: People, oidc: FakeActionsOidc) -> None:
    """A captured token can't be replayed, e.g. to report a failed deploy as a success."""
    team_id, leader = await team_with_repo(auth, people, repo_id=4108)
    r = run(4108, 1)
    token = oidc.sign(r, AUD)
    assert (await report(auth, token, "started")).status_code == 202
    replay = await report(auth, token, "succeeded")
    assert replay.status_code == 409
    assert replay.json()["detail"]["code"] == "token_used"
    assert (await page(leader, team_id))["latest"]["status"] == "in_progress"
    # The run reports again with a fresh token, as deploy/report.sh does for every report.
    assert (await report(auth, oidc.sign(r, AUD), "failed")).status_code == 202
    assert (await page(leader, team_id))["latest"]["status"] == "failed"


async def test_only_the_team_sees_its_deploys(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, _ = await team_with_repo(auth, people, repo_id=4106, app_url=None)
    other = await people(OTHER)
    response = await send(other, "GET", f"/api/deployments/teams/{team_id}")
    assert response.status_code == 404
    signed_out = await auth.client.get(f"/api/deployments/teams/{team_id}")
    assert signed_out.status_code == 401


async def test_without_an_address_yet(
    auth: AuthHarness, people: People, oidc: FakeActionsOidc
) -> None:
    team_id, leader = await team_with_repo(auth, people, repo_id=4107, app_url=None)
    view = await page(leader, team_id)
    assert (view["state"], view["app_url"], view["latest"]) == ("no_address", None, None)


@pytest.fixture(autouse=True)
async def _reset_verifier() -> AsyncIterator[None]:
    yield
    set_verifier(None)
