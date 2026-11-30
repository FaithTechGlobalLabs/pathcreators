"""A reclaimed or reset account can't keep Creator access through a device sign-in it approved
earlier (X-8 follow-up): the approval is denied by the reclaim or reset, and ``exchange``
refuses any approval older than the account's last credential reset."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select, text

from pathcreators.security.device.models import AuthorizationStatus, DeviceAuthorization
from pathcreators.security.passwords.hashing import hash_password_sync
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import (
    Clock,
    approved_team,
    auth,
    clock,
    me,
    oauth_error,
    poll,
    sign_in_creator,
    start,
    token_rows,
)
from tests.db.test_teams_api import DANIEL, People, _db, ok, people

__all__ = ["auth", "clock", "people"]

SQUATTER_PASSWORD = "lamp river orange kite"


async def _make_squatted(auth: AuthHarness) -> None:
    """Daniel's account as if someone had set it up from an unlocked invite link: unproven
    address, vouched, with a password the squatter chose."""
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE user_identities SET email_verified = false, email_verified_via = NULL, "
                "email_vouched_via = 'invite' WHERE subject = :e"
            ),
            {"e": DANIEL},
        )
        await db.execute(
            text(
                "INSERT INTO user_passwords (user_id, password_hash, changed_at) "
                "SELECT user_id, :h, now() FROM user_identities WHERE subject = :e"
            ),
            {"h": hash_password_sync(SQUATTER_PASSWORD), "e": DANIEL},
        )
        await db.commit()


async def _approved_code(
    auth: AuthHarness, people: People, clock: Clock
) -> tuple[dict[str, str], str]:
    """The squatter (signed in as Daniel) approves a Creator sign-in, not yet collected."""
    _, team_id = await approved_team(auth, people)
    squatter = await people(DANIEL)
    await _make_squatted(auth)
    started = await start(auth.client, device_name="squatters-laptop")
    await ok(squatter, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]})
    await ok(
        squatter,
        "POST",
        "/api/creator/device/approve",
        {"user_code": started["user_code"], "team_id": team_id},
    )
    clock.advance(started["interval"])
    return started, team_id


async def _status(auth: AuthHarness) -> list[str]:
    async with (await _db(auth)).session() as db:
        return list((await db.execute(select(DeviceAuthorization.status))).scalars())


async def _live_tokens(auth: AuthHarness) -> int:
    return sum(1 for row in await token_rows(auth) if row.revoked_at is None)


async def test_a_reclaim_denies_an_approved_creator_sign_in(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    started, _ = await _approved_code(auth, people, clock)
    async with auth.from_ip("203.0.113.90") as owner:
        assert (await owner.sign_in(DANIEL)).json()["password_removed"] is True
    assert await _status(auth) == [AuthorizationStatus.DENIED.value]

    collected = await poll(auth.client, started["device_code"])
    assert oauth_error(collected) == "access_denied"
    assert "password was reset" in collected.json()["error_description"]
    assert await _live_tokens(auth) == 0


async def test_exchange_refuses_an_approval_older_than_a_credential_reset(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    """Defence in depth: even if the approval row were left approved, ``exchange`` compares
    its decision time with ``users.credentials_reset_at``."""
    started, _ = await _approved_code(auth, people, clock)
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE users SET credentials_reset_at = :t WHERE id = "
                "(SELECT user_id FROM user_identities WHERE subject = :e)"
            ),
            {"t": datetime.now(UTC), "e": DANIEL},
        )
        await db.commit()
    assert await _status(auth) == [AuthorizationStatus.APPROVED.value]
    assert oauth_error(await poll(auth.client, started["device_code"])) == "access_denied"
    assert await _live_tokens(auth) == 0


async def test_a_collection_racing_a_reclaim_leaves_no_live_token(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    started, _ = await _approved_code(auth, people, clock)
    async with auth.from_ip("203.0.113.91") as owner:
        await owner.refresh_csrf()
        await owner.start(DANIEL)
        code = owner.code_for(DANIEL)
        signed_in, collected = await asyncio.gather(
            owner.post("/api/auth/sign-in/code", {"email": DANIEL, "code": code}),
            poll(auth.client, started["device_code"]),
        )
    assert signed_in.status_code == 200
    assert signed_in.json()["password_removed"] is True
    # Exactly one outcome: collected first (then revoked by the reclaim), or refused.
    assert collected.status_code in (200, 400)
    if collected.status_code == 400:
        assert oauth_error(collected) == "access_denied"
    assert await _live_tokens(auth) == 0


async def test_a_password_reset_also_denies_approved_creator_sign_ins(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    started, _ = await _approved_code(auth, people, clock)
    token = await _reset_token(auth, people)
    async with auth.from_ip("203.0.113.92") as holder:
        assert await _use_reset(holder, token) == 200
    assert await _status(auth) == [AuthorizationStatus.DENIED.value]
    assert oauth_error(await poll(auth.client, started["device_code"])) == "access_denied"


NEW_PASSWORD = "seven quiet harbour lights"


async def _reset_token(auth: AuthHarness, people: People) -> str:
    """An admin makes a reset link for Daniel; returns its token."""
    admin = await people("root@example.org")
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "INSERT INTO role_grants (id, user_id, role) SELECT gen_random_uuid(), id, "
                "'admin' FROM users WHERE email = 'root@example.org' ON CONFLICT DO NOTHING"
            )
        )
        await db.commit()
    made = await admin.post("/api/invites/reset", {"email": DANIEL})
    assert made.status_code == 201, made.text
    return str(made.json()["url"]).split("#token=")[1]


async def _use_reset(holder: AuthHarness, token: str) -> int:
    await holder.refresh_csrf()
    response = await holder.post(
        "/api/auth/invite/accept", {"token": token, "password": NEW_PASSWORD}
    )
    return response.status_code


async def test_a_reset_revokes_live_builder_tokens_everywhere(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    issued = await sign_in_creator(auth.client, daniel, team_id, clock)
    assert (await me(auth.client, issued["access_token"])).status_code == 200

    token = await _reset_token(auth, people)
    async with auth.from_ip("203.0.113.93") as holder:
        assert await _use_reset(holder, token) == 200

    after = await me(auth.client, issued["access_token"])
    assert after.status_code == 401
    rows = await token_rows(auth)
    assert [r.revoked_reason for r in rows] == ["password_reset"]
    assert (await daniel.client.get("/api/auth/me")).status_code == 401


async def test_exchange_refuses_an_approval_from_a_session_older_than_the_reset(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    """Decided after the reset stamp, but by a session that started before it."""
    started, _ = await _approved_code(auth, people, clock)
    async with (await _db(auth)).session() as db:
        await db.execute(
            text(
                "UPDATE users SET credentials_reset_at = ("
                " SELECT decided_at - interval '1 millisecond' FROM device_authorizations)"
                " WHERE id = (SELECT user_id FROM user_identities WHERE subject = :e)"
            ),
            {"e": DANIEL},
        )
        await db.commit()
    assert oauth_error(await poll(auth.client, started["device_code"])) == "access_denied"
    assert await _live_tokens(auth) == 0


async def test_an_approval_racing_a_reset_mints_nothing_that_survives(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    token = await _reset_token(auth, people)
    started = await start(auth.client, device_name="daniels-laptop")
    await ok(daniel, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]})
    async with auth.from_ip("203.0.113.94") as holder:
        await holder.refresh_csrf()
        approved, reset = await asyncio.gather(
            daniel.post(
                "/api/creator/device/approve",
                {"user_code": started["user_code"], "team_id": team_id},
            ),
            holder.post("/api/auth/invite/accept", {"token": token, "password": NEW_PASSWORD}),
        )
    assert reset.status_code == 200
    assert approved.status_code in (200, 401)
    clock.advance(started["interval"])
    collected = await poll(auth.client, started["device_code"])
    if collected.status_code == 200:
        assert (await me(auth.client, collected.json()["access_token"])).status_code == 401
    assert await _live_tokens(auth) == 0


async def test_a_collection_racing_a_reset_leaves_no_live_token(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    daniel = await people(DANIEL)
    token = await _reset_token(auth, people)
    started = await start(auth.client, device_name="daniels-laptop")
    await ok(daniel, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]})
    await ok(
        daniel,
        "POST",
        "/api/creator/device/approve",
        {"user_code": started["user_code"], "team_id": team_id},
    )
    clock.advance(started["interval"])
    async with auth.from_ip("203.0.113.95") as holder:
        await holder.refresh_csrf()
        collected, reset = await asyncio.gather(
            poll(auth.client, started["device_code"]),
            holder.post("/api/auth/invite/accept", {"token": token, "password": NEW_PASSWORD}),
        )
    assert reset.status_code == 200
    if collected.status_code == 200:
        # Collected first: the reset revoked it.
        assert (await me(auth.client, collected.json()["access_token"])).status_code == 401
    else:
        assert oauth_error(collected) == "access_denied"
    assert await _live_tokens(auth) == 0


# --- one clock for resets and sessions (review item 2) -------------------------------------


async def _approve_with(browser: AuthHarness, auth: AuthHarness, team_id: str) -> int:
    started = await start(auth.client, device_name="laptop")
    await browser.refresh_csrf()
    await ok(browser, "POST", "/api/creator/device/lookup", {"user_code": started["user_code"]})
    response = await browser.post(
        "/api/creator/device/approve", {"user_code": started["user_code"], "team_id": team_id}
    )
    return response.status_code


async def test_the_session_a_reset_starts_can_approve_creator(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    token = await _reset_token(auth, people)
    async with auth.from_ip("203.0.113.99") as holder:
        assert await _use_reset(holder, token) == 200
        assert await _approve_with(holder, auth, team_id) == 200


async def test_the_session_a_reclaim_starts_can_approve_creator(
    auth: AuthHarness, people: People, clock: Clock
) -> None:
    _, team_id = await approved_team(auth, people)
    await people(DANIEL)
    await _make_squatted(auth)
    async with auth.from_ip("203.0.113.98") as owner:
        assert (await owner.sign_in(DANIEL)).json()["password_removed"] is True
        assert await _approve_with(owner, auth, team_id) == 200
