"""``GET /api/creator/deploys`` on a real database (E10.S4, CRT-03, CRT-04): a builder token
sees its own team's deploys (the team page's view), recorded through the real deploy-status
callback with tokens from the fake GitHub Actions token service.

The end-to-end demo with the real ``creator`` and ``claude`` is
``test_creator_commands_demo.py``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx2 import AsyncClient
from sqlalchemy import text, update

from pathcreators.orchestrator.state.models import TeamEnvironment
from pathcreators.team_repos.models import TeamRepository
from tests.db._auth_support import AuthHarness
from tests.db.test_deployments import AUD, oidc, report
from tests.db.test_device_flow import (
    Clock,
    approved_team,
    auth,
    clock,
    set_window,
    sign_in_creator,
)
from tests.db.test_teams_api import DANIEL, People, _db, people
from tests.fakes.actions import FakeActionsOidc, RunClaims

__all__ = ["auth", "clock", "oidc", "people"]

URL = "/api/creator/deploys"
APP = "https://lamplight.bn1.apps.example.org"


async def _setup(
    auth: AuthHarness, people: People, clock: Clock, repo_id: int
) -> tuple[str, str, str]:
    """Daniel's approved team with its repository and web address, and his builder token."""
    event_id, team_id = await approved_team(auth, people)
    async with (await _db(auth)).session() as db:
        db.add(
            TeamRepository(
                team_id=uuid.UUID(team_id),
                event_id=uuid.UUID(event_id),
                name=f"bn1-lamplight-{repo_id}",
                github_id=repo_id,
                full_name=f"faithtech-sandbox/bn1-lamplight-{repo_id}",
                requested_at=datetime.now(UTC),
            )
        )
        # Approval made the environment; it is ready and has its web address now.
        await db.execute(
            update(TeamEnvironment)
            .where(TeamEnvironment.team_id == uuid.UUID(team_id))
            .values(state="ready", app_url=APP)
        )
        await db.commit()
    daniel = await people(DANIEL)
    async with auth.from_ip("192.0.2.10") as terminal:
        issued = await sign_in_creator(terminal.client, daniel, team_id, clock)
    return event_id, team_id, str(issued["access_token"])


def _run(repo_id: int, run_id: int, sha: str) -> RunClaims:
    return RunClaims(
        repository=f"faithtech-sandbox/bn1-lamplight-{repo_id}",
        repository_id=repo_id,
        sha=sha,
        run_id=run_id,
    )


async def _deploys(client: AsyncClient, token: str | None) -> tuple[int, Any, dict[str, str]]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = await client.get(URL, headers=headers)
    return response.status_code, response.json(), dict(response.headers)


async def test_a_builder_follows_a_deploy_from_push_to_live(
    auth: AuthHarness, people: People, clock: Clock, oidc: FakeActionsOidc
) -> None:
    _, team_id, token = await _setup(auth, people, clock, repo_id=5101)
    async with auth.from_ip("192.0.2.10") as terminal:
        code, body, headers = await _deploys(terminal.client, token)
        assert code == 200, body
        assert headers["cache-control"] == "no-store"
        assert body["team_id"] == team_id
        assert body["state"] == "never_deployed"
        assert body["app_url"] == APP
        assert body["latest"] is None

        good = _run(5101, 1, "a" * 40)
        assert (await report(auth, oidc.sign(good, AUD), "started")).status_code == 202
        _, body, _ = await _deploys(terminal.client, token)
        assert body["state"] == "deploying"
        assert body["latest"]["commit_sha"] == good.sha
        assert body["latest"]["status"] == "in_progress"

        assert (await report(auth, oidc.sign(good, AUD), "succeeded")).status_code == 202
        _, body, _ = await _deploys(terminal.client, token)
        assert body["state"] == "live"
        assert body["live"]["commit_sha"] == good.sha
        assert body["latest"]["log_url"].endswith("/bn1-lamplight-5101/actions/runs/1/attempts/1")

        # The next change fails: the builder sees why and that the last good one is still live.
        bad = _run(5101, 2, "b" * 40)
        assert (await report(auth, oidc.sign(bad, AUD), "started")).status_code == 202
        failed = await report(auth, oidc.sign(bad, AUD), "failed", "cancelled")
        assert failed.status_code == 202
        _, body, _ = await _deploys(terminal.client, token)
        assert body["state"] == "failed"
        assert body["latest"]["commit_sha"] == bad.sha
        assert body["latest"]["status"] == "failed"
        assert body["latest"]["message"] == "cancelled"
        assert body["live"]["commit_sha"] == good.sha
        assert [d["short_sha"] for d in body["recent"]] == ["bbbbbbb", "aaaaaaa"]


async def test_no_token_a_bad_token_or_a_former_member_gets_nothing(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id, token = await _setup(auth, people, clock, repo_id=5102)
    async with auth.from_ip("192.0.2.10") as terminal:
        code, body, _ = await _deploys(terminal.client, None)
        assert code == 401, body
        assert body["detail"]["code"] == "not_signed_in"
        code, body, _ = await _deploys(terminal.client, "pcb_" + "x" * 30)
        assert code == 401, body
        # A builder taken off the team whose token wasn't revoked yet sees nothing: the same
        # 404 as for a team that doesn't exist (team_repos.service.access).
        async with (await _db(auth)).session() as db:
            await db.execute(
                text(
                    "DELETE FROM memberships m USING users u WHERE u.id = m.user_id"
                    " AND m.team_id = :t AND u.email = :e"
                ),
                {"t": uuid.UUID(team_id), "e": DANIEL},
            )
            await db.commit()
        code, body, _ = await _deploys(terminal.client, token)
        assert code == 404, body
        assert "app_url" not in body


async def test_a_revoked_token_gets_nothing(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id, token = await _setup(auth, people, clock, repo_id=5103)
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE builder_tokens SET revoked_at = now(), revoked_reason = 'signed_out'"
                " WHERE team_id = :t"
            ),
            {"t": uuid.UUID(team_id)},
        )
        await db.commit()
    async with auth.from_ip("192.0.2.10") as terminal:
        code, body, headers = await _deploys(terminal.client, token)
    assert code == 401, body
    assert body["detail"]["code"] == "not_signed_in"
    assert headers["cache-control"] == "no-store"


async def test_a_token_after_the_window_and_its_grace_gets_nothing(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    event_id, _, token = await _setup(auth, people, clock, repo_id=5104)
    async with auth.from_ip("192.0.2.10") as terminal:
        code, _, _ = await _deploys(terminal.client, token)
        assert code == 200
        # Closed two hours ago: past the hour of grace a token keeps after the close.
        await set_window(auth, event_id, timedelta(hours=-2))
        code, body, _ = await _deploys(terminal.client, token)
    assert code == 401, body
    assert body["detail"]["code"] == "not_signed_in"


async def test_the_session_says_whether_anything_is_live(
    auth: AuthHarness, people: People, clock: Clock, oidc: FakeActionsOidc
) -> None:
    """The status line says "the one before is still up" only when there is one (E10.S4)."""
    _, _, token = await _setup(auth, people, clock, repo_id=5105)
    first, second = _run(5105, 1, "c" * 40), _run(5105, 2, "d" * 40)
    headers = {"Authorization": f"Bearer {token}"}
    async with auth.from_ip("192.0.2.10") as terminal:
        for status in ("started", "failed"):
            assert (await report(auth, oidc.sign(first, AUD), status)).status_code == 202
        deploy = (await terminal.client.get("/api/creator/session", headers=headers)).json()
        assert deploy["deploy"]["state"] == "failed"
        assert deploy["deploy"]["live_sha"] is None, "a failed first deploy: nothing is live"
        for status in ("started", "succeeded"):
            assert (await report(auth, oidc.sign(second, AUD), status)).status_code == 202
        third = _run(5105, 3, "e" * 40)
        for status in ("started", "failed"):
            assert (await report(auth, oidc.sign(third, AUD), status)).status_code == 202
        deploy = (await terminal.client.get("/api/creator/session", headers=headers)).json()
        assert deploy["deploy"]["state"] == "failed"
        assert deploy["deploy"]["live_sha"] == "ddddddd", "the last good one is still up"
