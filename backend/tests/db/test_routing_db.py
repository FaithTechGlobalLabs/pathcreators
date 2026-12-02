"""Upstreams and routing policies as data, on a real database (E06.S7 T1, T2, T5, T6 gate).

* ``/api/admin/routing``: admins add, change and remove upstreams; credentials are named,
  never sent or returned; subscription seats are refused (ADR-010).
* Routing policy per event: an other provider can't be put in a policy until its capability
  test passed for its current configuration (GW-15); changing the upstream voids the result.
* The gateway's ``DbPolicySource`` serves the policy from memory and reloads it when the
  routing version moves.
* The console's usage view shows which upstream served each request, and usage per upstream.
"""

from __future__ import annotations

import base64
import os
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import func, select, text

from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.audit.models import AuditEvent
from pathcreators.domain.upstreams.models import RoutingPolicyRow
from pathcreators.domain.upstreams.routing import record_capability_test
from pathcreators.domain.upstreams.service import get_upstream
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, get_or_create_user, grant_role
from pathcreators.gateway.metering.writer import BufferedUsageWriter
from pathcreators.gateway.providers.policy import RoutingPolicy
from pathcreators.gateway.providers.routing import DbPolicySource, MemoryRoutingVersion
from pathcreators.gateway.proxy.usage import UsageRecord
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._events_support import insert_event

URL = "/api/admin/routing"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, isolated_settings: Path
) -> AsyncIterator[AuthHarness]:
    master = base64.b64encode(os.urandom(32)).decode()
    (isolated_settings / "credentials_master_key").write_text(master)
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        database: Database = harness.app.state.database
        async with database.session() as db:
            await db.execute(text("DELETE FROM routing_policies"))
            await db.execute(text("DELETE FROM upstreams"))
            await db.execute(text("DELETE FROM org_credentials"))
            await db.commit()
        yield harness


async def _sign_in(auth: AuthHarness, email: str, role: Role | None, **scope: Any) -> None:
    await auth.sign_in(email)
    if role is None:
        return
    database: Database = auth.app.state.database
    async with database.session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role, **scope)
        await db.commit()


async def _send(auth: AuthHarness, method: str, url: str, json: Any = None) -> Response:
    return await auth.client.request(method, url, json=json, headers={"X-CSRF-Token": auth.csrf})


async def _credential(auth: AuthHarness, name: str, kind: str) -> str:
    value = "fake-" + secrets.token_urlsafe(24)  # generated per run
    r = await _send(
        auth, "POST", "/api/admin/credentials", {"name": name, "kind": kind, "value": value}
    )
    assert r.status_code == 201, r.text
    return value


ANTHROPIC = {
    "name": "anthropic-1",
    "type": "anthropic_api",
    "base_url": "https://api.anthropic.com",
    "credential": "anthropic-pool-1",
}
BEDROCK = {
    "name": "bedrock-1",
    "type": "cloud_claude",
    "base_url": "https://bedrock-runtime.us-east-1.amazonaws.com",
    "credential": "aws-bedrock",
    "tier": 2,
    "model_map": {"*": "us.anthropic.claude-sonnet-4-5-20250929-v1:0"},
    "settings": {"provider": "bedrock", "region": "us-east-1"},
}
OSS = {
    "name": "oss-1",
    "type": "other_provider",
    "base_url": "https://llm.example.org/v1",
    "credential": "oss-cred",
    "tier": 3,
    "model_map": {"*": "open-coder-70b"},
    "capabilities": {"context_tokens": 128000, "max_output_tokens": 8192},
    "settings": {"provider": "openai"},
}


async def _fleet(auth: AuthHarness) -> list[str]:
    values = [
        await _credential(auth, "anthropic-pool-1", "anthropic_api_key"),
        await _credential(auth, "aws-bedrock", "cloud_credential"),
        await _credential(auth, "oss-cred", "provider_api_key"),
    ]
    for body in (ANTHROPIC, BEDROCK, OSS):
        r = await _send(auth, "POST", f"{URL}/upstreams", body)
        assert r.status_code == 201, r.text
    return values


async def _passing_test(
    auth: AuthHarness,
    name: str = "oss-1",
    passed: bool = True,
    served: str = "open-coder-70b",
    fingerprint: str | None = None,
) -> None:
    database: Database = auth.app.state.database
    async with database.session() as db:
        upstream = await get_upstream(db, name)
        await record_capability_test(
            db,
            upstream,
            passed=passed,
            task="mock",
            served_model=served,
            claude_code_version="2.1.332",
            results={"tools": {"Write": 1, "Bash": 2, "Read": 1, "Edit": 1}, "failures": []},
            ran_at=datetime.now(UTC),
            actor=audit.Actor.system("test"),
            fingerprint=fingerprint,
        )
        await db.commit()


async def _event(auth: AuthHarness) -> uuid.UUID:
    database: Database = auth.app.state.database
    async with database.session() as db:
        event_id = await insert_event(db)
        await db.commit()
    return event_id


async def test_admin_manages_upstreams_without_ever_seeing_a_credential(auth: AuthHarness) -> None:
    database: Database = auth.app.state.database
    async with database.session() as db:
        # Only this test's audit rows: earlier tests in the same database change upstreams too.
        before = await db.scalar(select(func.coalesce(func.max(AuditEvent.seq), 0)))
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    values = await _fleet(auth)
    listed = await _send(auth, "GET", f"{URL}/upstreams")
    assert listed.status_code == 200
    assert listed.headers["cache-control"] == "no-store"
    rows = {u["name"]: u for u in listed.json()}
    assert rows["bedrock-1"]["credential"] == "aws-bedrock"  # named, never the value
    assert rows["bedrock-1"]["provider"] == "bedrock"
    assert rows["oss-1"]["level"] == "claude_code"
    for value in values:
        assert value not in listed.text

    changed = await _send(auth, "PATCH", f"{URL}/upstreams/anthropic-1", {"enabled": False})
    assert changed.status_code == 200, changed.text
    assert changed.json()["enabled"] is False
    gone = await _send(auth, "DELETE", f"{URL}/upstreams/bedrock-1")
    assert gone.status_code == 204
    assert {u["name"] for u in (await _send(auth, "GET", f"{URL}/upstreams")).json()} == {
        "anthropic-1",
        "oss-1",
    }
    async with database.session() as db:
        actions = set(
            (
                await db.execute(
                    select(AuditEvent.action).where(
                        AuditEvent.action.like("upstream.%"), AuditEvent.seq > before
                    )
                )
            ).scalars()
        )
    # Switching it off alone reads as "disabled", not "changed (enabled)" (#43).
    assert {"upstream.registered", "upstream.disabled", "upstream.removed"} <= actions
    assert "upstream.updated" not in actions
    tiered = await _send(
        auth, "PATCH", f"{URL}/upstreams/anthropic-1", {"enabled": True, "tier": 2}
    )
    assert tiered.status_code == 200, tiered.text
    async with database.session() as db:
        updated = (
            await db.execute(
                select(AuditEvent.details).where(
                    AuditEvent.action == "upstream.updated", AuditEvent.seq > before
                )
            )
        ).scalar_one()
    assert updated == {"name": "anthropic-1", "changed": ["enabled", "tier"], "enabled": True}


async def test_bad_upstreams_are_refused_with_plain_reasons(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _credential(auth, "anthropic-pool-1", "anthropic_api_key")
    await _credential(auth, "aws-bedrock", "cloud_credential")
    seat = await _send(auth, "POST", f"{URL}/upstreams", {**ANTHROPIC, "type": "subscription"})
    assert seat.status_code == 422
    assert "ADR-010" in seat.json()["detail"]["message"]
    wrong_kind = await _send(
        auth, "POST", f"{URL}/upstreams", {**BEDROCK, "credential": "anthropic-pool-1"}
    )
    assert wrong_kind.status_code == 422
    assert wrong_kind.json()["detail"]["fields"]["credential"]
    no_region = await _send(
        auth, "POST", f"{URL}/upstreams", {**BEDROCK, "settings": {"provider": "bedrock"}}
    )
    assert no_region.status_code == 422
    assert "region" in no_region.json()["detail"]["message"]
    missing = await _send(auth, "POST", f"{URL}/upstreams", {**ANTHROPIC, "credential": "nope"})
    assert missing.status_code == 422
    assert (await _send(auth, "POST", f"{URL}/upstreams", ANTHROPIC)).status_code == 201
    taken = await _send(auth, "POST", f"{URL}/upstreams", ANTHROPIC)
    assert taken.status_code == 409


async def test_only_admins_change_routing(auth: AuthHarness) -> None:
    await _sign_in(auth, "someone@example.org", None)
    assert (await _send(auth, "GET", f"{URL}/upstreams")).status_code == 403
    assert (await _send(auth, "POST", f"{URL}/upstreams", ANTHROPIC)).status_code == 403


async def test_other_providers_need_a_current_passing_capability_test(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _fleet(auth)
    event_id = await _event(auth)
    policy = {
        "tiers": [["anthropic-1"], ["bedrock-1"], ["oss-1"]],
        "allowed_types": ["anthropic_api", "cloud_claude", "other_provider"],
        "allowed_models": ["claude-*"],
    }
    refused = await _send(auth, "PUT", f"{URL}/events/{event_id}/policy", policy)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "capability_test_required"
    assert refused.json()["detail"]["upstreams"] == ["oss-1"]

    await _passing_test(auth, passed=False)
    assert (await _send(auth, "PUT", f"{URL}/events/{event_id}/policy", policy)).status_code == 409

    await _passing_test(auth)  # the latest run passed
    stored = await _send(auth, "PUT", f"{URL}/events/{event_id}/policy", policy)
    assert stored.status_code == 200, stored.text
    effective = {e["upstream"]: e for e in stored.json()["effective"]}
    assert effective["anthropic-1"]["tier"] == 1
    assert effective["bedrock-1"]["tier"] == 2
    assert effective["oss-1"]["serves"] is True
    assert effective["oss-1"]["tier"] == 3

    # Changing what the provider is voids the result: it stops serving at once.
    moved = await _send(
        auth, "PATCH", f"{URL}/upstreams/oss-1", {"model_map": {"*": "another-model"}}
    )
    assert moved.status_code == 200
    assert moved.json()["capability"]["current"] is False
    assert moved.json()["capability"]["counts"] is False
    view = await _send(auth, "GET", f"{URL}/events/{event_id}/policy")
    oss = next(e for e in view.json()["effective"] if e["upstream"] == "oss-1")
    assert oss["serves"] is False
    assert "capability test" in oss["reason"]
    assert (await _send(auth, "PUT", f"{URL}/events/{event_id}/policy", policy)).status_code == 409


async def test_policy_validation(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _fleet(auth)
    event_id = await _event(auth)
    url = f"{URL}/events/{event_id}/policy"
    cases = [
        ({"allowed_types": ["subscription"]}, "allowed_types"),
        ({"tiers": [["ghost"]]}, "tiers"),
        ({"tiers": [["anthropic-1"], ["anthropic-1"]]}, "tiers"),
        ({"tiers": [["oss-1"]]}, "tiers"),  # type not allowed by this policy
        ({"allowed_models": []}, "allowed_models"),
    ]
    for body, field in cases:
        r = await _send(auth, "PUT", url, body)
        assert r.status_code == 422, (body, r.text)
        assert field in r.json()["detail"].get("fields", {}), (body, r.json())
    weak = await _send(
        auth, "PATCH", f"{URL}/upstreams/oss-1", {"capabilities": {"context_tokens": 32000}}
    )
    assert weak.json()["level"] == "chat"
    await _passing_test(auth)
    unsuitable = await _send(
        auth,
        "PUT",
        url,
        {"tiers": [["oss-1"]], "allowed_types": ["other_provider"]},
    )
    assert unsuitable.status_code == 422
    assert "can't run Claude Code" in unsuitable.json()["detail"]["message"]
    reset = await _send(auth, "DELETE", url)
    assert reset.json()["custom"] is False


async def test_removing_an_upstream_takes_it_out_of_policies(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _fleet(auth)
    event_id = await _event(auth)
    body = {"tiers": [["anthropic-1"], ["bedrock-1"]]}
    assert (await _send(auth, "PUT", f"{URL}/events/{event_id}/policy", body)).status_code == 200
    assert (await _send(auth, "DELETE", f"{URL}/upstreams/bedrock-1")).status_code == 204
    view = await _send(auth, "GET", f"{URL}/events/{event_id}/policy")
    assert view.json()["tiers"] == [["anthropic-1"]]


async def test_the_gateway_reads_policies_from_memory_and_reloads_on_a_version_bump(
    auth: AuthHarness,
) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _fleet(auth)
    event_id = await _event(auth)
    database: Database = auth.app.state.database
    version = MemoryRoutingVersion()
    now = [1000.0]
    source = DbPolicySource(
        database.session,
        RoutingPolicy(),
        accept_mock_tests=True,
        version=version,
        refresh_seconds=30,
        check_seconds=1,
        clock=lambda: now[0],
    )
    default = await source.policy_for(event_id)
    assert default.tiers == ()  # no row yet: the default policy
    body = {"tiers": [["bedrock-1"], ["anthropic-1"]]}
    assert (await _send(auth, "PUT", f"{URL}/events/{event_id}/policy", body)).status_code == 200
    now[0] += 2
    assert (await source.policy_for(event_id)).tiers == ()  # cached: nobody bumped
    await version.bump()  # what the admin API does through Redis
    now[0] += 2
    assert (await source.policy_for(event_id)).tiers == (("bedrock-1",), ("anthropic-1",))
    # Without Redis the refresh interval still applies (GW-13: within 1 minute).
    quiet = DbPolicySource(
        database.session,
        RoutingPolicy(),
        accept_mock_tests=True,
        refresh_seconds=30,
        clock=lambda: now[0],
    )
    await quiet.policy_for(event_id)
    async with database.session() as db:
        row = (
            await db.execute(select(RoutingPolicyRow).where(RoutingPolicyRow.event_id == event_id))
        ).scalar_one()
        row.tiers = [["anthropic-1"]]
        await db.commit()
    now[0] += 31
    assert (await quiet.policy_for(event_id)).tiers == (("anthropic-1",),)


async def test_the_console_shows_which_upstream_served_each_request(auth: AuthHarness) -> None:
    await _sign_in(auth, "manager@example.org", None)
    database: Database = auth.app.state.database
    event_id = await _event(auth)
    team_id = uuid.uuid4()
    async with database.session() as db:
        lead = await get_or_create_user(
            db, VerifiedIdentity(EMAIL_ISSUER, "lead-r@example.org", "lead-r@example.org", True)
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:t, :e, 'Lamplight', :l, 'approved')"
            ),
            {"t": team_id, "e": event_id, "l": lead.id},
        )
        manager = await find_user_by_email(db, "manager@example.org")
        assert manager is not None
        await grant_role(db, manager.id, Role.EVENT_MANAGER, event_id=event_id)
        await db.commit()
    started = time.time()
    writer = BufferedUsageWriter(database.session)  # the gateway's own write path
    for i, (upstream, served, attempts) in enumerate(
        [
            ("anthropic-1", "claude-sonnet-4-5", ["anthropic-1:ok"]),
            ("anthropic-1", "claude-sonnet-4-5", ["anthropic-1:ok"]),
            (
                "bedrock-1",
                "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
                ["anthropic-1:5xx", "bedrock-1:ok"],
            ),
        ]
    ):
        record = UsageRecord(
            route="/v1/messages",
            started_at=started + i,
            team_id=team_id,
            event_id=event_id,
            status=200,
            outcome="ok",
            requested_model="claude-sonnet-4-5",
            served_model=served,
            upstream=upstream,
            input_tokens=100,
            output_tokens=20,
            cost_micros=700,
            attempts=attempts,
            complete=True,
        )
        writer.add(record)
    await writer.flush()
    r = await _send(auth, "GET", f"{URL}/events/{event_id}/usage?limit=10")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [q["upstream"] for q in body["recent"]] == ["bedrock-1", "anthropic-1", "anthropic-1"]
    assert body["recent"][0]["attempts"] == ["anthropic-1:5xx", "bedrock-1:ok"]
    assert body["recent"][0]["team_name"] == "Lamplight"
    by = {u["upstream"]: u for u in body["by_upstream"]}
    assert by["anthropic-1"]["requests"] == 2
    assert by["bedrock-1"]["cost_usd"] == 0.0007
    # Someone else's event: refused.
    other = await _event(auth)
    assert (await _send(auth, "GET", f"{URL}/events/{other}/usage")).status_code == 403


async def test_clearance_is_per_tested_configuration_and_per_model(auth: AuthHarness) -> None:
    """A result made with an older configuration clears nothing; each mapped model needs its
    own passing run; the gateway checks both on every request."""
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _fleet(auth)
    event_id = await _event(auth)
    mapping = {"*": "open-coder-70b", "claude-opus-5-5": "open-coder-405b"}
    database: Database = auth.app.state.database
    async with database.session() as db:
        before = (await get_upstream(db, "oss-1")).spec().fingerprint()
    moved = await _send(auth, "PATCH", f"{URL}/upstreams/oss-1", {"model_map": mapping})
    assert moved.status_code == 200
    # The run started before the admin's change: its result is stored with the tested setup.
    await _passing_test(auth, fingerprint=before)
    policy = {
        "tiers": [["anthropic-1"], ["oss-1"]],
        "allowed_types": ["anthropic_api", "other_provider"],
    }
    url = f"{URL}/events/{event_id}/policy"
    assert (await _send(auth, "PUT", url, policy)).status_code == 409
    await _passing_test(auth)  # the current setup, the default model only
    assert (await _send(auth, "PUT", url, policy)).status_code == 200

    source = DbPolicySource(database.session, RoutingPolicy(), accept_mock_tests=True)
    routed = await source.policy_for(event_id)
    async with database.session() as db:
        oss = (await get_upstream(db, "oss-1")).spec()
    assert routed.admits(oss, "claude-sonnet-4-5")
    assert "open-coder-405b" in (routed.refusal(oss, "claude-opus-5-5") or "")
    await _passing_test(auth, served="open-coder-405b")
    fresh = DbPolicySource(database.session, RoutingPolicy(), accept_mock_tests=True)
    assert (await fresh.policy_for(event_id)).admits(oss, "claude-opus-5-5")
    # Mock results never clear a provider in staging or production.
    strict = DbPolicySource(database.session, RoutingPolicy(), accept_mock_tests=False)
    assert not (await strict.policy_for(event_id)).admits(oss, "claude-sonnet-4-5")


async def test_anthropic_key_upstreams_must_point_at_anthropic(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    await _credential(auth, "anthropic-pool-1", "anthropic_api_key")
    elsewhere = await _send(
        auth, "POST", f"{URL}/upstreams", {**ANTHROPIC, "base_url": "https://llm.example.org"}
    )
    assert elsewhere.status_code == 422
    assert "other_provider" in elsewhere.json()["detail"]["message"]
