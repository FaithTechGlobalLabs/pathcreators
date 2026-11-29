"""/api/admin/credentials on a real database: write-only, admin-only, audited (E06.S2.T1)."""

from __future__ import annotations

import asyncio
import base64
import os
import secrets
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import text

from pathcreators.db.session import Database
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.security.credentials import CredentialSettings, CredentialStore
from pathcreators.security.credentials.cli import main as credentials_cli
from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness

URL = "/api/admin/credentials"


def master_key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def secret_value() -> str:
    return "sk-ant-api03-" + secrets.token_urlsafe(32)  # generated per run, never a real key


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, isolated_settings: Path
) -> AsyncIterator[AuthHarness]:
    (isolated_settings / "credentials_master_key").write_text(master_key())
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        database: Database = harness.app.state.database
        async with database.session() as db:
            await db.execute(text("DELETE FROM upstreams"))
            await db.execute(text("DELETE FROM org_credentials"))
            await db.commit()
        yield harness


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


async def _create(auth: AuthHarness, value: str, name: str = "anthropic-key-1") -> Response:
    body = {"name": name, "kind": "anthropic_api_key", "description": "Pool key 1", "value": value}
    return await _send(auth, "POST", URL, body)


async def test_admin_creates_lists_and_rotates_but_never_reads_back(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    first, second = secret_value(), secret_value()

    created = await _create(auth, first)
    assert created.status_code == 201, created.text
    body = created.json()
    assert set(body) == {
        "id",
        "name",
        "kind",
        "description",
        "version",
        "encryption_key_id",
        "created_at",
        "updated_at",
        "rotated_at",
        "retired_at",
    }
    assert body["version"] == 1
    assert body["encryption_key_id"].startswith("kek-")
    assert first not in created.text
    assert created.headers["cache-control"] == "no-store"

    listed = await auth.client.get(URL)
    assert listed.status_code == 200
    assert [c["name"] for c in listed.json()] == ["anthropic-key-1"]
    assert first not in listed.text

    rotated = await _send(auth, "POST", f"{URL}/{body['id']}/rotate", {"value": second})
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["version"] == 2
    assert rotated.json()["rotated_at"] is not None
    assert second not in rotated.text

    database: Database = auth.app.state.database
    async with database.session() as db:
        row = (await db.execute(text("SELECT * FROM org_credentials"))).mappings().one()
        stored = b"".join(row[c] for c in ("ciphertext", "nonce", "wrapped_dek", "dek_nonce"))
        assert first.encode() not in stored
        assert second.encode() not in stored
        # server side, the store opens the current value (and only the current one)
        store = CredentialStore(get_settings(CredentialSettings).keyring())
        assert (await store.reveal(db, uuid.UUID(body["id"]))).get_secret_value() == second
        audit = (
            await db.execute(
                text(
                    "SELECT action, details::text AS details FROM audit_events "
                    "WHERE target_type = 'credential' AND target_id = :id ORDER BY seq"
                ),
                {"id": body["id"]},
            )
        ).all()
    assert [a.action for a in audit] == ["credential.created", "credential.rotated"]
    assert all(first not in a.details and second not in a.details for a in audit)
    assert '"version": 2' in audit[1].details


@pytest.mark.parametrize("role", [None, Role.EVENT_MANAGER])
async def test_only_admins(auth: AuthHarness, role: Role | None) -> None:
    await _sign_in(auth, "someone@example.org", role)
    assert (await auth.client.get(URL)).status_code == 403
    assert (await _create(auth, secret_value())).status_code == 403


async def test_signed_out_and_csrf(auth: AuthHarness) -> None:
    assert (await auth.client.get(URL)).status_code == 401
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    body = {"name": "k-1", "kind": "other", "value": secret_value()}
    response = await auth.client.post(URL, json=body)  # no CSRF header
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "csrf_failed"


async def test_refusals_never_echo_the_value(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    value = secret_value()
    cases: list[tuple[dict[str, Any], int, str]] = [
        ({"name": "Bad Name!", "kind": "anthropic_api_key", "value": value}, 422, "name"),
        ({"name": "k-1", "kind": "subscription", "value": value}, 422, "kind"),
        ({"name": "k-1", "kind": "anthropic_api_key"}, 422, "value"),
        ({"kind": "anthropic_api_key", "value": value}, 422, "name"),
        ({"name": "k-1", "kind": "other", "value": "tiny"}, 422, "value"),
    ]
    for body, status, field in cases:
        response = await _send(auth, "POST", URL, body)
        assert response.status_code == status, body
        assert response.json()["detail"]["code"] == "invalid_credential"
        assert field in response.json()["detail"]["fields"]
        assert value not in response.text
    # an unexpected field is refused by the schema; the error names it, not the secret
    response = await _send(
        auth, "POST", URL, {"name": "k-1", "kind": "other", "value": value, "x": 1}
    )
    assert response.status_code == 422
    assert value not in response.text


async def test_duplicate_name_and_unknown_id(auth: AuthHarness) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    assert (await _create(auth, secret_value())).status_code == 201
    again = await _create(auth, secret_value())
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "credential_name_taken"
    missing = await _send(auth, "POST", f"{URL}/{uuid.uuid4()}/rotate", {"value": secret_value()})
    assert missing.status_code == 404


async def test_without_a_master_key_the_store_says_so(
    auth: AuthHarness, isolated_settings: Path
) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    (isolated_settings / "credentials_master_key").unlink()
    get_settings.cache_clear()
    response = await auth.client.get(URL)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "credential_store_unavailable"


async def test_master_key_rotation_with_the_rewrap_command(
    auth: AuthHarness,
    isolated_settings: Path,
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _sign_in(auth, "admin@example.org", Role.ADMIN)
    value = secret_value()
    created = (await _create(auth, value)).json()

    old = (isolated_settings / "credentials_master_key").read_text()
    (isolated_settings / "credentials_master_key_previous").write_text(old)
    (isolated_settings / "credentials_master_key").write_text(master_key())
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    get_settings.cache_clear()
    assert await asyncio.to_thread(credentials_cli, ["rewrap"]) == 0
    assert "Re-sealed 1 credential(s)" in capsys.readouterr().out

    (isolated_settings / "credentials_master_key_previous").unlink()  # the old key is gone now
    get_settings.cache_clear()
    listed = (await auth.client.get(URL)).json()
    assert listed[0]["encryption_key_id"] != created["encryption_key_id"]
    database: Database = auth.app.state.database
    async with database.session() as db:
        store = CredentialStore(get_settings(CredentialSettings).keyring())
        assert (await store.reveal(db, uuid.UUID(created["id"]))).get_secret_value() == value
        actions = (
            await db.execute(
                text("SELECT action FROM audit_events WHERE target_id = :id ORDER BY seq"),
                {"id": created["id"]},
            )
        ).scalars()
        assert list(actions) == ["credential.created", "credential.rewrapped"]


async def test_cli_put_reads_the_value_from_a_file(
    auth: AuthHarness,
    tmp_path: Path,
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    value = secret_value()
    source = tmp_path / "value"
    source.write_text(value + "\n")
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    get_settings.cache_clear()
    args = ["put", "cli-key", "--kind", "anthropic_api_key", "--from-file", str(source)]
    assert await asyncio.to_thread(credentials_cli, args) == 0
    assert (
        await asyncio.to_thread(credentials_cli, ["rotate", "cli-key", "--from-file", str(source)])
        == 0
    )
    assert await asyncio.to_thread(credentials_cli, ["list"]) == 0
    out = capsys.readouterr().out
    assert "cli-key" in out
    assert "v2" in out
    assert value not in out
