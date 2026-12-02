"""Fixes from the X-8 security review: each test fails without its fix.

1. ``grant`` never hands a role to an invite-tainted account (a squatter would get it).
2. A session started by a reset or a reclaim can approve a Creator sign-in (one clock).
3. A stolen *locked* link loses its password at the owner's first email sign-in.
4. Argon2 never runs while the request holds a database connection.
5. The reclaim runs under the account lock, after the identity is found.
6. One unlocked link can't be used to test which addresses have accounts.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from pathcreators.db.session import Database
from pathcreators.domain.users.cli import main
from pathcreators.security.auth import router as auth_router
from pathcreators.security.invites import router as invites_router
from pathcreators.security.invites.service import MAX_FAILED_ACCEPTS
from pathcreators.security.passwords import hashing
from pathcreators.security.passwords import router as passwords_router
from tests.db._auth_support import AuthHarness
from tests.db.test_invites import (
    ADMIN,
    MAYA,
    PASSWORD,
    _accept,
    _as_admin,
    _event,
    _make_one,
    _password_sign_in,
    _preview,
    _scalar,
    _token,
)
from tests.db.test_invites_cli import _cli, auth

__all__ = ["auth"]

VICTIM = "new.staffer@example.org"


def _database(auth: AuthHarness) -> Database:
    database: Database = auth.app.state.database
    return database


async def _squat(auth: AuthHarness, capsys: pytest.CaptureFixture[str], email: str) -> None:
    """Someone opens an unlocked link and sets up ``email`` with their own password."""
    code, out = await _cli(capsys, "--role", "participant")
    assert code == 0, out
    async with auth.from_ip("203.0.113.70") as squatter:
        made = await _accept(squatter, _token(out.strip().splitlines()[-1]), email=email)
        assert made.status_code == 200, made.text


async def _grant(*argv: str) -> int:
    return await asyncio.to_thread(main, ["grant", *argv])


# --- 1. grant and invite-tainted accounts ------------------------------------------------------


async def test_grant_refuses_an_account_an_invite_link_set_up(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str], engine: AsyncEngine
) -> None:
    """The reviewer's scenario: a squatter sets up the address of someone about to be made
    admin, then the admin runs grant. The squatter must not become admin."""
    await _squat(auth, capsys, VICTIM)
    assert await _grant("--email", VICTIM, "--role", "admin") == 2
    out = capsys.readouterr().out
    assert "unverified account created through an invite link" in out
    assert "--reclaim" in out
    assert await _scalar(engine, "SELECT count(*) FROM role_grants") == 0
    async with auth.from_ip("203.0.113.71") as squatter:
        signed_in = await _password_sign_in(squatter, VICTIM, PASSWORD)
        assert "admin" not in signed_in.json()["user"]["roles"]
        assert (await squatter.client.get("/api/invites")).status_code == 403


async def test_grant_with_reclaim_wipes_the_squatter_first(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str], engine: AsyncEngine
) -> None:
    await _squat(auth, capsys, VICTIM)
    async with auth.from_ip("203.0.113.72") as squatter:
        assert (await _password_sign_in(squatter, VICTIM, PASSWORD)).status_code == 200
        assert await _grant("--email", VICTIM, "--role", "admin", "--reclaim") == 0
        out = capsys.readouterr().out
        assert "Removed the invite password" in out
        assert "Granted admin" in out
        assert (await squatter.client.get("/api/auth/me")).status_code == 401
        assert (await _password_sign_in(squatter, VICTIM, PASSWORD)).status_code == 400
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
    assert (
        await _scalar(
            engine,
            "SELECT count(*) FROM audit_events WHERE action = 'account.wiped_before_grant'",
        )
        >= 1
    )
    async with auth.from_ip("203.0.113.73") as owner:
        assert "admin" in (await owner.sign_in(VICTIM)).json()["user"]["roles"]


async def test_grant_still_bootstraps_people_who_never_signed_in(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str]
) -> None:
    assert await _grant("--email", "fresh@example.org", "--role", "admin") == 0
    assert await _grant("--email", "fresh@example.org", "--role", "admin") == 0
    assert "already has admin" in capsys.readouterr().out


async def test_an_event_manager_link_never_lands_on_an_existing_unproven_account(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str]
) -> None:
    await _as_admin(auth)
    event = await _event(auth)
    # Made while the address had no account; someone then squats it with an unlocked link.
    token = await _make_one(auth, role="event-manager", event_id=str(event), email=VICTIM)
    await _squat(auth, capsys, VICTIM)
    async with auth.from_ip("203.0.113.74") as holder:
        refused = await _accept(holder, token, email=None)
        assert refused.status_code == 409
    # And a new one for that address is refused when it is made.
    again = await auth.post(
        "/api/invites", {"role": "event-manager", "event_id": str(event), "email": VICTIM}
    )
    assert again.status_code == 409


# --- 2. one clock: see test_invites_device.py (it needs the Creator sign-in app) ---------------


# --- 3. a stolen locked link ---------------------------------------------------------------------


async def test_a_locked_link_used_by_someone_else_is_taken_back_by_the_owner(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    event = await _event(auth)
    token = await _make_one(auth, role="event-manager", event_id=str(event), email=MAYA)
    async with auth.from_ip("198.51.100.80") as thief:
        assert (await _accept(thief, token, email=None)).status_code == 200
        async with auth.from_ip("198.51.100.81") as owner:
            body = (await owner.sign_in(MAYA)).json()
            assert body["password_removed"] is True
            # The role the link named stays with the address's owner.
            assert body["user"]["event_roles"] == [
                {"event_id": str(event), "role": "event-manager"}
            ]
        assert (await thief.client.get("/api/auth/me")).status_code == 401
        assert (await _password_sign_in(thief, MAYA, PASSWORD)).status_code == 400
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
    assert (
        await _scalar(
            engine,
            "SELECT details->>'was' FROM audit_events "
            "WHERE action = 'account.reclaimed_by_email_owner' ORDER BY seq DESC LIMIT 1",
        )
        == "invite_verified"
    )


# --- 4. no connection held while hashing ---------------------------------------------------------


async def test_argon2_never_runs_while_a_connection_is_held(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = _database(auth).engine.pool
    held: list[int] = []
    real_hash, real_verify = hashing.hash_password, hashing.verify_password

    async def hash_spy(password: str) -> str:
        held.append(pool.checkedout())  # type: ignore[attr-defined]
        return await real_hash(password)

    async def verify_spy(stored: str | None, password: str) -> bool:
        held.append(pool.checkedout())  # type: ignore[attr-defined]
        return await real_verify(stored, password)

    monkeypatch.setattr(invites_router, "hash_password", hash_spy)
    monkeypatch.setattr(passwords_router, "verify_password", verify_spy)
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("192.0.2.150") as maya:
        assert (await _accept(maya, token)).status_code == 200
        await maya.post("/api/auth/sign-out")
        assert (await _password_sign_in(maya, MAYA, PASSWORD)).status_code == 200
    assert held == [0, 0]


async def test_other_requests_get_a_connection_while_hashing_is_saturated(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every hashing slot busy, and more sign-ins queued behind them: a plain page still
    answers, because nobody waiting for Argon2 holds a pool connection."""
    gate = asyncio.Event()
    real_verify = hashing.verify_password

    async def slow_verify(stored: str | None, password: str) -> bool:
        await gate.wait()
        return await real_verify(stored, password)

    monkeypatch.setattr(passwords_router, "verify_password", slow_verify)
    waiting = [
        asyncio.create_task(_password_sign_in(auth, f"p{i}@example.org", PASSWORD))
        for i in range(30)
    ]
    await asyncio.sleep(0.2)
    async with asyncio.timeout(5):
        health = await auth.client.get("/api/auth/session")
    assert health.status_code == 200
    gate.set()
    results = await asyncio.gather(*waiting)
    assert {r.status_code for r in results} == {400}


# --- 5. the reclaim can't be outrun --------------------------------------------------------------


async def test_a_setup_committed_just_before_the_owner_signs_in_is_reclaimed(
    auth: AuthHarness, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The squatter's setup commits after the owner's code is checked but before the account
    lookup. The reclaim runs on the identity found under the lock, so it still happens."""
    from pathcreators.domain.users.service import create_invited_user
    from pathcreators.domain.users.service import get_or_create_user as real
    from pathcreators.security.passwords.service import set_password_hash

    raced = False

    async def squat_first(db: Any, identity: Any, **kw: Any) -> Any:
        nonlocal raced
        if not raced:
            raced = True
            async with _database(auth).session() as other:
                user = await create_invited_user(
                    other, VICTIM, "Squatter", address_named_by_organiser=False
                )
                await set_password_hash(
                    other, user.id, hashing.hash_password_sync(PASSWORD), source="invite_setup"
                )
                await other.commit()
        return await real(db, identity, **kw)

    monkeypatch.setattr(auth_router, "get_or_create_user", squat_first)
    async with auth.from_ip("203.0.113.80") as owner:
        await owner.refresh_csrf()
        await owner.start(VICTIM)
        signed_in = await owner.post(
            "/api/auth/sign-in/code", {"email": VICTIM, "code": owner.code_for(VICTIM)}
        )
    assert signed_in.status_code == 200
    assert signed_in.json()["password_removed"] is True
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0


# --- 6. one unlocked link is not an account oracle -----------------------------------------------


async def test_the_form_is_checked_before_whether_an_account_exists(
    auth: AuthHarness,
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.90") as prober:
        weak = await _accept(prober, token, email=ADMIN, password="short")
        assert weak.status_code == 422  # the policy speaks first, not "account exists"
        assert "password" in weak.json()["detail"]["fields"]


async def test_probing_addresses_burns_the_link(
    auth: AuthHarness, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    hashed: list[str] = []
    real_hash = hashing.hash_password

    async def hash_spy(password: str) -> str:
        hashed.append(password)
        return await real_hash(password)

    monkeypatch.setattr(invites_router, "hash_password", hash_spy)
    await _as_admin(auth)
    taken = [f"member{i}@example.org" for i in range(MAX_FAILED_ACCEPTS)]
    for email in taken:
        async with auth.from_ip("203.0.113.91") as member:
            await member.sign_in(email)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.92") as prober:
        for email in taken:
            tried = await _accept(prober, token, email=email)
            assert tried.status_code == 409
            assert tried.json()["detail"]["code"] == "account_exists"
        assert len(hashed) == MAX_FAILED_ACCEPTS  # the same Argon2 work as a real setup
        burned = await _accept(prober, token, email="unused@example.org")
        assert burned.status_code == 404
        assert (await _preview(prober, token)).status_code == 404
    assert (
        await _scalar(engine, "SELECT count(*) FROM audit_events WHERE action = 'invite.burned'")
        >= 1
    )


async def test_a_few_mistakes_dont_burn_a_link(auth: AuthHarness) -> None:
    await _as_admin(auth)
    token = await _make_one(auth, email=MAYA)
    async with auth.from_ip("203.0.113.93") as maya:
        for _ in range(3):
            assert (await _accept(maya, token, email="typo@example.org")).status_code == 422
        for _ in range(5):
            assert (await _accept(maya, token, email=None, password="short")).status_code == 422
        assert (await _accept(maya, token, email=None)).status_code == 200


# --- a reclaim also closes links still open for the address ------------------------------------


async def test_a_reset_link_issued_before_a_reclaim_stops_working(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str], engine: AsyncEngine
) -> None:
    await _squat(auth, capsys, VICTIM)
    await _as_admin(auth)
    early = await auth.post("/api/invites/reset", {"email": VICTIM})
    assert early.status_code == 201
    async with auth.from_ip("203.0.113.94") as owner:
        assert (await owner.sign_in(VICTIM)).json()["password_removed"] is True
    async with auth.from_ip("203.0.113.70") as squatter:
        late = await _accept(
            squatter, _token(early.json()["url"]), name=None, email=None, password=PASSWORD
        )
        assert late.status_code == 404
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
    assert (
        await _scalar(
            engine,
            "SELECT details->>'open_invite_links_revoked' FROM audit_events "
            "WHERE action = 'account.reclaimed_by_email_owner' ORDER BY seq DESC LIMIT 1",
        )
        == "1"
    )


async def test_grant_reclaim_also_closes_open_links_for_the_address(
    auth: AuthHarness, capsys: pytest.CaptureFixture[str]
) -> None:
    await _squat(auth, capsys, VICTIM)
    await _as_admin(auth)
    early = await auth.post("/api/invites/reset", {"email": VICTIM})
    assert await _grant("--email", VICTIM, "--role", "event-manager", "--reclaim") == 0
    async with auth.from_ip("203.0.113.70") as squatter:
        assert (await _preview(squatter, _token(early.json()["url"]))).status_code == 404


async def test_a_reset_link_racing_the_owners_reclaim_never_deadlocks(
    auth: AuthHarness,
    capsys: pytest.CaptureFixture[str],
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lock order user → invite link. The reset accept is held just after it has used (and
    locked) its link while the owner's email sign-in starts its reclaim, which locks the
    account and then revokes the address's open links. Taken in opposite orders, Postgres
    would kill one of them ("deadlock detected", a 500). In the same order the reclaim waits,
    then runs: the owner ends up with the account, nobody else with a password or session."""
    from pathcreators.security.invites import service as invites_service

    await _squat(auth, capsys, VICTIM)
    await _as_admin(auth)
    reset = await auth.post("/api/invites/reset", {"email": VICTIM})
    token = _token(reset.json()["url"])
    link_used = asyncio.Event()
    real_use_link = invites_service.use_link

    async def use_link_then_pause(*args: Any, **kwargs: Any) -> Any:
        used = await real_use_link(*args, **kwargs)
        link_used.set()
        await asyncio.sleep(0.5)  # the owner's sign-in reaches its locks meanwhile
        return used

    monkeypatch.setattr(invites_service, "use_link", use_link_then_pause)
    async with auth.from_ip("203.0.113.95") as holder, auth.from_ip("203.0.113.96") as owner:
        await owner.refresh_csrf()
        await owner.start(VICTIM)
        code = owner.code_for(VICTIM)
        await holder.refresh_csrf()
        accepting = asyncio.create_task(
            holder.post("/api/auth/invite/accept", {"token": token, "password": PASSWORD})
        )
        await asyncio.wait_for(link_used.wait(), timeout=10)
        signed_in = await owner.post("/api/auth/sign-in/code", {"email": VICTIM, "code": code})
        used = await accepting
        assert used.status_code == 200, used.text
        assert signed_in.status_code == 200, signed_in.text
        assert signed_in.json()["password_removed"] is True
        assert (await holder.client.get("/api/auth/me")).status_code == 401
        assert (await owner.client.get("/api/auth/me")).status_code == 200
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
