"""The access-check pipeline (E06.S2.T2 structure, GW-01, GW-02), with the stub lookups.

The real token and team lookups come from E06.S1.T1 and E05.S4.T1; these tests pin the
pipeline's order, its statuses and the messages Claude Code shows.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from pathcreators.gateway.access.pipeline import (
    AccessDenied,
    AccessPipeline,
    BuilderStep,
    Caller,
    DenialKind,
    EventWindowStep,
    TeamStatus,
    TokenStep,
    standard_pipeline,
)
from pathcreators.gateway.access.stub import StubAccess, UnavailableLookups
from tests.gateway.conftest import gateway, msg_body


def test_pipeline_order_is_token_builder_team_window() -> None:
    stub = StubAccess()
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub)
    assert pipeline.step_names == ["token", "builder", "team", "window"]


def test_pipeline_must_start_with_the_token() -> None:
    stub = StubAccess()
    with pytest.raises(ValueError, match="token step"):
        AccessPipeline([BuilderStep(stub), TokenStep(stub)])


async def _deny(stub: StubAccess, token: str | None, now: datetime | None = None) -> AccessDenied:
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub)
    with pytest.raises(AccessDenied) as caught:
        await pipeline.authorize(Caller(token=token, now=now or datetime.now(UTC)))
    return caught.value


async def test_grant_carries_ids_only() -> None:
    stub = StubAccess.with_one_builder("pcb_good")
    pipeline = standard_pipeline(tokens=stub, builders=stub, teams=stub, windows=stub)
    grant = await pipeline.authorize(Caller(token="pcb_good", now=datetime.now(UTC)))
    builder = next(iter(stub.builders.values()))
    assert grant.builder_id == builder.builder_id
    assert grant.team_id == builder.team_id
    assert grant.event_id == builder.event_id


async def test_token_problems_are_auth_denials() -> None:
    stub = StubAccess.with_one_builder("pcb_good")
    assert (await _deny(stub, None)).code == "no_token"
    denial = await _deny(stub, "pcb_bad")
    assert denial.code == "bad_token"
    assert denial.kind is DenialKind.AUTH
    assert "creator login" in denial.message


async def test_each_policy_check_has_its_own_message() -> None:
    stub = StubAccess()
    event = stub.add_event("Beirut Build Night")
    approved = stub.add_team()
    stub.add_builder("pcb_left", team_id=approved, event_id=event, on_team=False)
    stub.add_builder("pcb_paused", team_id=approved, event_id=event, suspended=True)
    pending = stub.add_team(approved=False)
    stub.add_builder("pcb_pending", team_id=pending, event_id=event)
    paused_team = stub.add_team(suspended=True)
    stub.add_builder("pcb_team_paused", team_id=paused_team, event_id=event)
    stub.add_builder("pcb_no_team", team_id=uuid.uuid4(), event_id=event)
    rejected = stub.add_team(approved=False)
    stub.teams[rejected] = TeamStatus(approved=False, rejected=True)
    stub.add_builder("pcb_rejected", team_id=rejected, event_id=event)
    withdrawn = stub.add_team(approved=False)
    stub.teams[withdrawn] = TeamStatus(approved=False, withdrawn=True)
    stub.add_builder("pcb_withdrawn", team_id=withdrawn, event_id=event)

    cases = {
        "pcb_left": "builder_not_on_team",
        "pcb_paused": "builder_suspended",
        "pcb_pending": "team_not_approved",
        "pcb_team_paused": "team_suspended",
        "pcb_no_team": "team_not_approved",  # a team the directory doesn't know
        "pcb_rejected": "team_rejected",
        "pcb_withdrawn": "team_withdrawn",
    }
    for token, code in cases.items():
        denial = await _deny(stub, token)
        assert denial.code == code, token
        assert denial.kind is DenialKind.POLICY
        assert denial.message.startswith("PathCreators: ")


async def test_event_window() -> None:
    stub = StubAccess()
    now = datetime.now(UTC)
    later = stub.add_event("Later Night", opens_at=now + timedelta(hours=2))
    over = stub.add_event(
        "Last Week", opens_at=now - timedelta(days=7), closes_at=now - timedelta(days=6)
    )
    team = stub.add_team()
    stub.add_builder("pcb_early", team_id=team, event_id=later)
    stub.add_builder("pcb_late", team_id=team, event_id=over)
    stub.add_builder("pcb_lost", team_id=team, event_id=uuid.uuid4())
    early = await _deny(stub, "pcb_early")
    assert early.code == "window_not_open"
    assert "Later Night" in early.message
    late = await _deny(stub, "pcb_late")
    assert late.code == "event_closed"
    assert "event closed" in late.message
    assert (await _deny(stub, "pcb_lost")).code == "event_unknown"


async def test_default_lookups_fail_closed() -> None:
    pending = UnavailableLookups()
    pipeline = standard_pipeline(
        tokens=pending, builders=pending, teams=pending, windows=StubAccess()
    )
    with pytest.raises(AccessDenied) as caught:
        await pipeline.authorize(Caller(token="anything", now=datetime.now(UTC)))
    assert caught.value.code == "bad_token"
    assert await pending.team_status(uuid.uuid4()) is None
    assert not (await pending.builder_status(uuid.uuid4(), uuid.uuid4())).on_team


async def test_http_statuses_match_the_e02s1_error_matrix() -> None:
    """Invalid token → 401; policy denial → 429 + x-should-retry: false (ADR-002)."""
    async with gateway() as gw:
        r = await gw.client.post("/v1/messages", json=msg_body("hi"))
        assert r.status_code == 401
        assert r.json()["error"]["type"] == "authentication_error"
        assert r.json()["error"]["pathcreators_code"] == "no_token"
        assert r.headers["x-should-retry"] == "false"

        r = await gw.post("/v1/messages", msg_body("hi"), {"x-api-key": "pcb_wrong"})
        assert r.status_code == 401
        assert r.json()["error"]["pathcreators_code"] == "bad_token"

        builder = next(iter(gw.stub.builders.values()))
        gw.stub.teams[builder.team_id] = TeamStatus(approved=True, suspended=True)
        r = await gw.post("/v1/messages", msg_body("hi"))
        assert r.status_code == 429
        assert r.headers["x-should-retry"] == "false"
        error = r.json()["error"]
        assert error["type"] == "rate_limit_error"
        assert error["pathcreators_code"] == "team_suspended"

        window = gw.stub.windows[builder.event_id]
        gw.stub.teams[builder.team_id] = TeamStatus(approved=True)
        gw.stub.windows[builder.event_id] = type(window)(
            window.name, window.opens_at, datetime.now(UTC) - timedelta(seconds=1)
        )
        r = await gw.post("/v1/messages", msg_body("hi"))
        assert r.status_code == 429
        assert r.json()["error"]["pathcreators_code"] == "event_closed"
        assert gw.fakes["key-a"].requests == []  # refused before any upstream call
        assert [u.outcome for u in gw.usage.records] == [
            "denied:no_token",
            "denied:bad_token",
            "denied:team_suspended",
            "denied:event_closed",
        ]


async def test_access_runs_before_the_body_is_read() -> None:
    async with gateway() as gw:
        r = await gw.client.post("/v1/messages", content=b"{not json", headers={})
        assert r.status_code == 401


def test_window_step_name() -> None:
    assert EventWindowStep(StubAccess()).name == "window"
