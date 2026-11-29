"""The AI gateway admin screens' API on a real database (E12.S4, GW-12, NFR-01, NFR-07).

* Prices: admins add prices from now or a later date, with plain-word validation; scheduled
  prices can be withdrawn, prices that applied can't; history and audit entries stay.
* Capacity: the upstreams' declared limits add up to the pool figures event estimates use.
* Change log: every change to upstreams, routing, credentials and prices shows, with who.
* Rotation: rotating a credential tells the gateways.
* Retiring a credential: refused while an enabled upstream uses it; a retired key is never
  opened, assigned, enabled or rotated until restored.
* Admins only: event managers and builders get 403.

Each test creates its own uniquely named rows and removes only those.
"""

from __future__ import annotations

import base64
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text

from pathcreators.db.session import Database
from pathcreators.domain.pricing.service import load_price_book
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.security.credentials import (
    CredentialRetiredError,
    CredentialSettings,
    CredentialStore,
)
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness

URL = "/api/admin/ai-gateway"


TAG = uuid.uuid4().hex[:6]


def named(base: str) -> str:
    """A name only this module uses (the database is shared by the whole test session)."""
    return f"{base}-{TAG}"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, isolated_settings: Path
) -> AsyncIterator[AuthHarness]:
    master = base64.b64encode(os.urandom(32)).decode()
    (isolated_settings / "credentials_master_key").write_text(master)
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        yield harness
        database: Database = harness.app.state.database
        async with database.session() as db:
            like = {"tag": f"%-{TAG}"}
            await db.execute(text("DELETE FROM upstreams WHERE name LIKE :tag"), like)
            await db.execute(text("DELETE FROM org_credentials WHERE name LIKE :tag"), like)
            await db.execute(text("DELETE FROM model_prices WHERE model LIKE 'zz-test-%'"))
            await db.commit()


async def _sign_in(auth: AuthHarness, email: str, role: Role | None) -> None:
    await auth.sign_in(email)
    if role is None:
        return
    database: Database = auth.app.state.database
    async with database.session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role)
        await db.commit()


async def _send(auth: AuthHarness, method: str, url: str, json: Any = None) -> Response:
    return await auth.client.request(method, url, json=json, headers={"X-CSRF-Token": auth.csrf})


def _model() -> str:
    return f"zz-test-{uuid.uuid4().hex[:8]}"


def _price(model: str, **extra: Any) -> dict[str, Any]:
    return {"model": model, "input_usd_per_mtok": "3", "output_usd_per_mtok": "15", **extra}


async def test_only_admins_reach_the_ai_gateway_admin_api(auth: AuthHarness) -> None:
    await _sign_in(auth, f"sam-{uuid.uuid4().hex[:6]}@example.org", Role.EVENT_MANAGER)
    for method, path in (
        ("GET", "/prices"),
        ("POST", "/prices"),
        ("DELETE", f"/prices/{uuid.uuid4()}"),
        ("GET", "/capacity"),
        ("GET", "/changes"),
    ):
        r = await _send(auth, method, URL + path, _price(_model()) if method == "POST" else None)
        assert r.status_code == 403, (method, path, r.text)


async def test_admin_adds_a_price_now_and_one_for_later(auth: AuthHarness) -> None:
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    model = _model()
    now = await _send(auth, "POST", f"{URL}/prices", _price(model, note="List price"))
    assert now.status_code == 201, now.text
    body = now.json()
    assert body["status"] == "in_effect"
    assert body["cache_write_usd_per_mtok"] == "3.750000"  # 1.25 x input by default
    assert body["cache_read_usd_per_mtok"] == "0.300000"  # 0.1 x input
    assert now.headers["cache-control"] == "no-store"

    later = datetime.now(UTC) + timedelta(days=30)
    scheduled = await _send(
        auth,
        "POST",
        f"{URL}/prices",
        _price(model, input_usd_per_mtok="2.5", effective_from=later.isoformat()),
    )
    assert scheduled.status_code == 201, scheduled.text
    assert scheduled.json()["status"] == "scheduled"

    listed = (await auth.client.get(f"{URL}/prices")).json()
    mine = {p["id"]: p["status"] for p in listed if p["model"] == model}
    assert mine == {body["id"]: "in_effect", scheduled.json()["id"]: "scheduled"}
    assert any(p["model"] == "*" and p["status"] == "in_effect" for p in listed)  # seeded

    # The gateway's price book charges the current one now and the new one from its date.
    database: Database = auth.app.state.database
    async with database.session() as db:
        book = await load_price_book(db)
    assert str(book.price_for(model).input) == "3.000000"
    assert str(book.price_for(model, at=later + timedelta(seconds=1)).input) == "2.500000"

    # A newer price replaces the old one; the old one stays as history.
    newer = await _send(auth, "POST", f"{URL}/prices", _price(model, input_usd_per_mtok="2.9"))
    assert newer.status_code == 201, newer.text
    states = {
        p["id"]: p["status"]
        for p in (await auth.client.get(f"{URL}/prices")).json()
        if p["model"] == model
    }
    assert states[body["id"]] == "replaced"
    assert states[newer.json()["id"]] == "in_effect"


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"model": ""}, "model"),
        ({"model": "claude sonnet"}, "model"),
        ({"upstream": "Bedrock One"}, "upstream"),
        ({"input_usd_per_mtok": None}, "input_usd_per_mtok"),
        ({"input_usd_per_mtok": "-1"}, "input_usd_per_mtok"),
        ({"input_usd_per_mtok": "three"}, "input_usd_per_mtok"),
        ({"effective_from": "next tuesday"}, "effective_from"),
        ({"output_usd_per_mtok": "15000"}, "output_usd_per_mtok"),
        ({"cache_read_usd_per_mtok": "0.0000001"}, "cache_read_usd_per_mtok"),
        ({"effective_from": "2020-01-01T00:00:00Z"}, "effective_from"),
        ({"effective_from": "2099-01-01T00:00:00Z"}, "effective_from"),
        ({"note": "line one\nline two"}, "note"),
    ],
)
async def test_bad_prices_are_refused_with_plain_reasons(
    auth: AuthHarness, change: dict[str, Any], field: str
) -> None:
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    r = await _send(auth, "POST", f"{URL}/prices", {**_price(_model()), **change})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "invalid_price"
    assert field in detail["fields"], detail


async def test_scheduled_prices_can_be_withdrawn_but_charged_ones_stay(auth: AuthHarness) -> None:
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    model = _model()
    when = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0).isoformat()
    scheduled = await _send(auth, "POST", f"{URL}/prices", _price(model, effective_from=when))
    duplicate = await _send(auth, "POST", f"{URL}/prices", _price(model, effective_from=when))
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "price_exists"
    current = await _send(auth, "POST", f"{URL}/prices", _price(model))

    refused = await _send(auth, "DELETE", f"{URL}/prices/{current.json()['id']}")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "price_in_effect"
    withdrawn = await _send(auth, "DELETE", f"{URL}/prices/{scheduled.json()['id']}")
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "withdrawn"
    missing = await _send(auth, "DELETE", f"{URL}/prices/{scheduled.json()['id']}")
    assert missing.status_code == 404

    # Marked, not deleted: the row (and any price_ref to it) stays; it is never charged; the
    # same start time can be used again.
    listed = {p["id"]: p["status"] for p in (await auth.client.get(f"{URL}/prices")).json()}
    assert listed[scheduled.json()["id"]] == "withdrawn"
    database: Database = auth.app.state.database
    async with database.session() as db:
        book = await load_price_book(db)
        assert scheduled.json()["id"] not in {p.ref for p in book.prices}
    again = await _send(auth, "POST", f"{URL}/prices", _price(model, effective_from=when))
    assert again.status_code == 201, again.text

    async with database.session() as db:
        actions = (
            await db.execute(
                text(
                    "SELECT action FROM audit_events WHERE target_type = 'model_price'"
                    " AND details->>'model' = :m ORDER BY seq"
                ),
                {"m": model},
            )
        ).scalars()
        assert list(actions) == [
            "pricing.price_added",
            "pricing.price_added",
            "pricing.price_withdrawn",
            "pricing.price_added",
        ]


async def test_a_price_close_to_its_start_cant_be_withdrawn(auth: AuthHarness) -> None:
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    soon = (datetime.now(UTC) + timedelta(seconds=90)).isoformat()  # cache is 60 s: cutoff 120
    scheduled = await _send(auth, "POST", f"{URL}/prices", _price(_model(), effective_from=soon))
    assert scheduled.status_code == 201, scheduled.text
    assert scheduled.json()["status"] == "scheduled"
    closes = datetime.fromisoformat(scheduled.json()["withdrawal_closes_at"])
    assert closes < datetime.now(UTC)
    refused = await _send(auth, "DELETE", f"{URL}/prices/{scheduled.json()['id']}")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "price_in_effect"
    assert "gateways may already" in refused.json()["detail"]["message"]


async def _credential(auth: AuthHarness, name: str, kind: str = "anthropic_api_key") -> str:
    r = await _send(
        auth,
        "POST",
        "/api/admin/credentials",
        {"name": name, "kind": kind, "value": "fake-" + secrets.token_urlsafe(24)},
    )
    assert r.status_code == 201, r.text
    created: str = r.json()["id"]
    return created


async def test_capacity_adds_up_the_enabled_upstreams_limits(auth: AuthHarness) -> None:
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    start = (await auth.client.get(f"{URL}/capacity")).json()
    before = start["pool"]
    # Other tests' upstreams may already declare limits: count only what this test adds.
    declared = "ai_requests_per_hour" in start["from_upstreams"]
    rpm_before = before["ai_requests_per_hour"] if declared else 0
    key1, key2 = named("cap-1"), named("cap-2")
    await _credential(auth, named("cpool-1"))
    await _credential(auth, named("cpool-2"))
    for name, credential, limits in (
        (key1, named("cpool-1"), {"requests_per_minute": 50, "weight": 2}),
        (key2, named("cpool-2"), {"requests_per_minute": 30}),
    ):
        r = await _send(
            auth,
            "POST",
            "/api/admin/routing/upstreams",
            {
                "name": name,
                "type": "anthropic_api",
                "base_url": "https://api.anthropic.com",
                "credential": credential,
                "limits": limits,
            },
        )
        assert r.status_code == 201, r.text

    capacity = (await auth.client.get(f"{URL}/capacity")).json()
    assert capacity["pool"]["ai_requests_per_hour"] == rpm_before + (50 + 30) * 60
    assert capacity["pool"]["source"] == "upstream pool"
    assert "ai_requests_per_hour" in capacity["from_upstreams"]
    by_name = {u["name"]: u for u in capacity["upstreams"]}
    assert by_name[key1]["weight"] == 2
    assert by_name[key2]["tokens_per_minute"] is None

    # Disabling an upstream takes its limits out of the pool; editing limits is a PATCH.
    r = await _send(auth, "PATCH", f"/api/admin/routing/upstreams/{key2}", {"enabled": False})
    assert r.status_code == 200
    r = await _send(
        auth,
        "PATCH",
        f"/api/admin/routing/upstreams/{key1}",
        {"limits": {"requests_per_minute": 10}},
    )
    assert r.status_code == 200
    capacity = (await auth.client.get(f"{URL}/capacity")).json()
    assert capacity["pool"]["ai_requests_per_hour"] == rpm_before + 10 * 60
    assert before["design_requests_per_hour"] == capacity["pool"]["design_requests_per_hour"]

    bad = await _send(
        auth, "PATCH", f"/api/admin/routing/upstreams/{key1}", {"limits": {"concurrency": -1}}
    )
    assert bad.status_code == 422


async def test_the_change_log_shows_every_kind_of_change_with_who(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    bumps: list[str] = []

    async def changed() -> None:
        bumps.append("credentials")

    monkeypatch.setattr("pathcreators.security.credentials.router.credentials_changed", changed)
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    credential_id = await _credential(auth, named("pool-9"))
    r = await _send(
        auth,
        "POST",
        "/api/admin/routing/upstreams",
        {
            "name": named("key-9"),
            "type": "anthropic_api",
            "base_url": "https://api.anthropic.com",
            "credential": named("pool-9"),
        },
    )
    assert r.status_code == 201
    before = len(bumps)
    value = "fake-" + secrets.token_urlsafe(24)
    rotated = await _send(
        auth, "POST", f"/api/admin/credentials/{credential_id}/rotate", {"value": value}
    )
    assert rotated.status_code == 200
    assert len(bumps) == before + 1  # the gateways are told to reload at once
    await _send(auth, "POST", f"{URL}/prices", _price(_model()))

    changes = await auth.client.get(f"{URL}/changes?limit=10")
    assert changes.status_code == 200
    entries = changes.json()["entries"]
    assert [e["action"] for e in entries[:4]] == [
        "pricing.price_added",
        "credential.rotated",
        "upstream.registered",
        "credential.created",
    ]
    assert all(e["actor"]["type"] == "user" for e in entries[:4])
    assert value not in changes.text


async def test_retiring_a_key_takes_it_out_of_use_until_restored(auth: AuthHarness) -> None:
    await _sign_in(auth, "amal@example.org", Role.ADMIN)
    key, upstream = named("old-pool"), named("old-key")
    credential_id = await _credential(auth, key)
    r = await _send(
        auth,
        "POST",
        "/api/admin/routing/upstreams",
        {"name": upstream, "type": "anthropic_api", "base_url": "https://api.anthropic.com",
         "credential": key},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    base = f"/api/admin/credentials/{credential_id}"

    in_use = await _send(auth, "POST", f"{base}/retire")
    assert in_use.status_code == 409
    assert in_use.json()["detail"]["code"] == "credential_in_use"
    assert in_use.json()["detail"]["upstreams"] == [upstream]

    assert (await _send(auth, "PATCH", f"/api/admin/routing/upstreams/{upstream}",
                        {"enabled": False})).status_code == 200  # fmt: skip
    retired = await _send(auth, "POST", f"{base}/retire")
    assert retired.status_code == 200, retired.text
    assert retired.json()["retired_at"] is not None

    database: Database = auth.app.state.database
    async with database.session() as db:
        store = CredentialStore(get_settings(CredentialSettings).keyring())
        with pytest.raises(CredentialRetiredError):
            await store.reveal(db, uuid.UUID(credential_id))

    enable = await _send(auth, "PATCH", f"/api/admin/routing/upstreams/{upstream}",
                         {"enabled": True})  # fmt: skip
    assert enable.status_code == 422
    assert "retired" in enable.json()["detail"]["message"]
    assign = await _send(
        auth,
        "POST",
        "/api/admin/routing/upstreams",
        {"name": named("other"), "type": "anthropic_api",
         "base_url": "https://api.anthropic.com", "credential": key},
    )  # fmt: skip
    assert assign.status_code == 422
    assert "credential" in assign.json()["detail"]["fields"]
    rotate = await _send(auth, "POST", f"{base}/rotate", {"value": "fake-" + secrets.token_hex(8)})
    assert rotate.status_code == 409
    assert rotate.json()["detail"]["code"] == "credential_retired"

    restored = await _send(auth, "POST", f"{base}/restore")
    assert restored.status_code == 200
    assert restored.json()["retired_at"] is None
    enable = await _send(auth, "PATCH", f"/api/admin/routing/upstreams/{upstream}",
                         {"enabled": True})  # fmt: skip
    assert enable.status_code == 200, enable.text

    async with database.session() as db:
        actions = (
            await db.execute(
                text(
                    "SELECT action FROM audit_events WHERE target_type = 'credential'"
                    " AND target_id = :id ORDER BY seq"
                ),
                {"id": credential_id},
            )
        ).scalars()
        assert list(actions) == ["credential.created", "credential.retired", "credential.restored"]
