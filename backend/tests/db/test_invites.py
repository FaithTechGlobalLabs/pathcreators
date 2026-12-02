"""Invite links and email + password sign-in, end to end against Postgres (X-8).

Covers: making links (admin, event manager), the setup and reset flows, single use under a
race, expiry, revoking, the locked address, never taking over an existing account, the
password policy, password sign-in (generic errors, the dummy hash, rate limits, disabled
accounts), role grants (never admin), CSRF, the audit trail, and that no token or password
reaches a log.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import structlog
from httpx2 import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from pathcreators.db.session import Database
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.security.auth import router as auth_router
from pathcreators.security.auth.tokens import keyed_hash
from pathcreators.security.invites import router as invites_router
from pathcreators.security.invites import service as invites_service
from pathcreators.security.passwords import hashing
from pathcreators.security.passwords import router as passwords_router
from tests.db._auth_support import AuthHarness, auth_harness
from tests.db._events_support import insert_event

ADMIN = "root@example.org"
MAYA = "maya.cohen@example.org"
PASSWORD = "lamp river orange kite"
NEW_PASSWORD = "seven quiet harbour lights"
TOKEN_RE = re.compile(r"/invite#token=([A-Za-z0-9_\-]+)$")


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        await harness.refresh_csrf()
        yield harness


# --- helpers ------------------------------------------------------------------------------


def _database(auth: AuthHarness) -> Database:
    database: Database = auth.app.state.database
    return database


async def _grant(auth: AuthHarness, email: str, role: Role, event: uuid.UUID | None = None) -> None:
    async with _database(auth).session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role, event_id=event)
        await db.commit()


async def _event(auth: AuthHarness) -> uuid.UUID:
    async with _database(auth).session() as db:
        event = await insert_event(db)
        await db.commit()
    return event


async def _as_admin(auth: AuthHarness) -> None:
    await auth.sign_in(ADMIN)
    await _grant(auth, ADMIN, Role.ADMIN)


def _token(url: str) -> str:
    match = TOKEN_RE.search(url)
    assert match, url
    return match.group(1)


async def _make(auth: AuthHarness, **body: Any) -> list[dict[str, Any]]:
    response = await auth.post("/api/invites", body)
    assert response.status_code == 201, response.text
    links: list[dict[str, Any]] = response.json()["links"]
    return links


async def _make_one(auth: AuthHarness, **body: Any) -> str:
    return _token((await _make(auth, **body))[0]["url"])


async def _accept(
    browser: AuthHarness,
    token: str,
    *,
    name: str | None = "Maya Cohen",
    email: str | None = MAYA,
    password: str = PASSWORD,
) -> Response:
    await browser.refresh_csrf()
    return await browser.post(
        "/api/auth/invite/accept",
        {"token": token, "name": name, "email": email, "password": password},
    )


async def _password_sign_in(browser: AuthHarness, email: str, password: str) -> Response:
    await browser.refresh_csrf()
    return await browser.post("/api/auth/sign-in/password", {"email": email, "password": password})


async def _preview(browser: AuthHarness, token: str) -> Response:
    await browser.refresh_csrf()
    return await browser.post("/api/auth/invite/preview", {"token": token})


async def _scalar(engine: AsyncEngine, sql: str, **params: object) -> Any:
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar()


# --- making links ---------------------------------------------------------------------------


async def test_an_admin_makes_links_shown_once_and_stored_hashed(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    links = await _make(auth, count=3)
    assert len(links) == 3
    urls = [link["url"] for link in links]
    assert all(url.startswith("http://127.0.0.1:5173/invite#token=") for url in urls)
    assert len(set(urls)) == 3
    assert {link["status"] for link in links} == {"open"}
    assert links[0]["created_by_name"] == "Root"
    assert links[0]["role"] == "participant"

    listing = await auth.client.get("/api/invites")
    assert listing.status_code == 200
    assert len(listing.json()["links"]) == 3
    assert listing.json()["can_make_manager_links"] is True
    assert "url" not in listing.text
    assert "token" not in listing.text

    # Only a keyed hash is stored: no token text anywhere in the row.
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT * FROM invite_links"))).all()
    dumped = repr(rows)
    for url in urls:
        token = _token(url)
        assert token not in dumped
        assert token.encode() not in b"".join(r.token_hash for r in rows)
    key = auth.runtime.config.magic_link_key
    assert {bytes(r.token_hash) for r in rows} == {
        keyed_hash(key, "invite", _token(u)) for u in urls
    }


async def test_expiry_defaults_to_seven_days_and_can_be_chosen(auth: AuthHarness) -> None:
    from datetime import datetime, timedelta

    await _as_admin(auth)
    default = (await _make(auth))[0]
    later = (await _make(auth, days=30))[0]
    made = datetime.fromisoformat(default["created_at"])
    assert datetime.fromisoformat(default["expires_at"]) - made == pytest.approx(
        timedelta(days=7), abs=timedelta(seconds=5)
    )
    assert datetime.fromisoformat(later["expires_at"]) - made == pytest.approx(
        timedelta(days=30), abs=timedelta(seconds=5)
    )
    too_long = await auth.post("/api/invites", {"days": 31})
    assert too_long.status_code == 422


async def test_nobody_can_make_an_admin_link(auth: AuthHarness, engine: AsyncEngine) -> None:
    await _as_admin(auth)
    response = await auth.post("/api/invites", {"role": "admin"})
    assert response.status_code == 422
    assert response.json()["detail"]["fields"]["role"].startswith("Admin can't be given")
    # The database refuses it too, whoever writes the row.
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO invite_links (token_hash, purpose, role, expires_at) "
                    "VALUES (:h, 'setup', 'admin', now() + interval '1 day')"
                ),
                {"h": b"x" * 32},
            )


async def test_people_without_a_role_cant_make_or_see_links(auth: AuthHarness) -> None:
    await auth.sign_in(MAYA)
    assert (await auth.post("/api/invites", {})).status_code == 403
    assert (await auth.client.get("/api/invites")).status_code == 403
    assert (await auth.post("/api/invites/reset", {"email": MAYA})).status_code == 403


async def test_signed_out_people_get_401(auth: AuthHarness) -> None:
    assert (await auth.post("/api/invites", {})).status_code == 401
    assert (await auth.client.get("/api/invites")).status_code == 401


# --- the setup flow -------------------------------------------------------------------------


async def test_setup_then_sign_out_then_password_sign_in(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)

    async with auth.from_ip("203.0.113.7") as maya:
        preview = await _preview(maya, token)
        assert preview.status_code == 200
        body = preview.json()
        assert body["purpose"] == "setup"
        assert body["email"] is None
        assert body["role_label"] == "Participant"
        assert body["password_min_length"] == 12
        assert "12 characters" in body["password_rules"]

        signed_in = await _accept(maya, token, email="  Maya.Cohen@Example.org ")
        assert signed_in.status_code == 200, signed_in.text
        user = signed_in.json()["user"]
        assert user["email"] == MAYA
        assert user["display_name"] == "Maya Cohen"
        assert user["roles"] == ["participant"]
        me = await maya.client.get("/api/auth/me")
        assert me.status_code == 200

        assert (await maya.post("/api/auth/sign-out")).status_code == 200
        assert (await maya.client.get("/api/auth/me")).status_code == 401

        again = await _password_sign_in(maya, MAYA.upper(), PASSWORD)
        assert again.status_code == 200, again.text
        assert again.json()["user"]["id"] == user["id"]
        assert (await maya.client.get("/api/auth/me")).status_code == 200

    assert (
        await _scalar(
            engine,
            "SELECT email_verified::text || ' ' || email_vouched_via FROM user_identities "
            "WHERE subject = :e",
            e=MAYA,
        )
        == "false invite"  # the link named no address: vouched, not verified
    )
    assert (
        await _scalar(engine, "SELECT issuer FROM auth_sessions ORDER BY created_at DESC LIMIT 1")
        == "pathcreators:password"
    )
    stored = await _scalar(engine, "SELECT password_hash FROM user_passwords")
    assert str(stored).startswith("$argon2id$")
    assert PASSWORD not in str(stored)


async def test_the_magic_link_still_works_for_an_invited_account(auth: AuthHarness) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.8") as maya:
        first = (await _accept(maya, token)).json()["user"]["id"]
        await maya.post("/api/auth/sign-out")
        by_email = await maya.sign_in(MAYA)
        assert by_email.json()["user"]["id"] == first


async def test_a_link_works_once(auth: AuthHarness) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.9") as maya:
        assert (await _accept(maya, token)).status_code == 200
    async with auth.from_ip("203.0.113.10") as other:
        again = await _accept(other, token, email="other@example.org")
        assert again.status_code == 404
        assert again.json()["detail"]["code"] == "invalid_invite"
        assert "Ask the person who sent it" in again.json()["detail"]["message"]
        assert (await _preview(other, token)).status_code == 404


async def test_two_people_at_once_exactly_one_wins(auth: AuthHarness, engine: AsyncEngine) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("198.51.100.1") as a, auth.from_ip("198.51.100.2") as b:
        await a.refresh_csrf()
        await b.refresh_csrf()
        results = await asyncio.gather(
            a.post(
                "/api/auth/invite/accept",
                {"token": token, "name": "A", "email": "a@example.org", "password": PASSWORD},
            ),
            b.post(
                "/api/auth/invite/accept",
                {"token": token, "name": "B", "email": "b@example.org", "password": PASSWORD},
            ),
        )
    assert sorted(r.status_code for r in results) == [200, 404]
    assert await _scalar(engine, "SELECT count(*) FROM users WHERE email <> :e", e=ADMIN) == 1
    assert await _scalar(engine, "SELECT count(*) FROM invite_links WHERE used_at IS NOT NULL") == 1


async def test_an_expired_link_does_nothing(auth: AuthHarness, engine: AsyncEngine) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE invite_links SET expires_at = now() - interval '1 second'"))
    async with auth.from_ip("203.0.113.11") as maya:
        assert (await _preview(maya, token)).status_code == 404
        assert (await _accept(maya, token)).status_code == 404
    listing = await auth.client.get("/api/invites", params={"include_closed": "true"})
    assert listing.json()["links"][0]["status"] == "expired"
    assert (await auth.client.get("/api/invites")).json()["links"] == []


async def test_a_revoked_link_does_nothing(auth: AuthHarness) -> None:
    await _as_admin(auth)
    link = (await _make(auth))[0]
    token = _token(link["url"])
    revoked = await auth.post(f"/api/invites/{link['id']}/revoke")
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    async with auth.from_ip("203.0.113.12") as maya:
        preview = await _preview(maya, token)
        assert preview.status_code == 404
        assert preview.json()["detail"]["code"] == "invalid_invite"
        assert (await _accept(maya, token)).status_code == 404
    unknown = await auth.post(f"/api/invites/{uuid.uuid4()}/revoke")
    assert unknown.status_code == 404


async def test_a_made_up_token_gets_the_same_answer(auth: AuthHarness) -> None:
    preview = await _preview(auth, "A" * 43)
    assert preview.status_code == 404
    assert preview.json()["detail"]["code"] == "invalid_invite"


async def test_a_locked_link_only_works_for_its_address(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth, email=" Maya.Cohen@Example.org")
    async with auth.from_ip("203.0.113.13") as maya:
        preview = (await _preview(maya, token)).json()
        assert preview["email"] == MAYA

        wrong = await _accept(maya, token, email="someone.else@example.org")
        assert wrong.status_code == 422
        assert MAYA in wrong.json()["detail"]["fields"]["email"]
        assert await _scalar(engine, "SELECT used_at FROM invite_links") is None

        ok = await _accept(maya, token, email=None)
        assert ok.status_code == 200
        assert ok.json()["user"]["email"] == MAYA


async def test_a_setup_link_never_takes_over_an_existing_account(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    async with auth.from_ip("203.0.113.14") as maya:
        owner = (await maya.sign_in(MAYA)).json()["user"]["id"]

    await _as_admin(auth)
    locked = await auth.post("/api/invites", {"email": MAYA})
    assert locked.status_code == 409
    assert locked.json()["detail"]["code"] == "account_exists"
    assert "reset link" in locked.json()["detail"]["message"]

    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.15") as attacker:
        taken = await _accept(attacker, token, email=MAYA, password=NEW_PASSWORD)
        assert taken.status_code == 409
        assert taken.json()["detail"]["code"] == "account_exists"
        assert "Sign in instead" in taken.json()["detail"]["message"]
        assert (await attacker.client.get("/api/auth/me")).status_code == 401
        # The link wasn't used, and the account has no password.
        assert (await _preview(attacker, token)).status_code == 200
        assert (await _password_sign_in(attacker, MAYA, NEW_PASSWORD)).status_code == 400
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
    assert await _scalar(engine, "SELECT count(*) FROM users WHERE email = :e", e=MAYA) == 1
    assert owner


async def test_a_setup_link_cant_claim_an_account_an_admin_made_ahead(auth: AuthHarness) -> None:
    """`grant` makes an account before its first sign-in. A setup link can't claim it either:
    a reset link is the way to give that person a password."""
    from pathcreators.domain.users.service import ensure_user_for_email

    async with _database(auth).session() as db:
        await ensure_user_for_email(db, MAYA)
        await db.commit()
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.16") as maya:
        assert (await _accept(maya, token)).status_code == 409
    reset = await auth.post("/api/invites/reset", {"email": MAYA})
    assert reset.status_code == 201
    async with auth.from_ip("203.0.113.17") as maya:
        ok = await _accept(maya, _token(reset.json()["url"]), name=None, email=None)
        assert ok.status_code == 200


@pytest.mark.parametrize(
    ("password", "words"),
    [
        ("too short", "at least 12"),
        (MAYA, "email address"),
        ("password1234", "too easy"),
        ("x" * 129, "128 characters or fewer"),
    ],
)
async def test_the_password_policy_leaves_the_link_unused(
    auth: AuthHarness, password: str, words: str
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.18") as maya:
        weak = await _accept(maya, token, password=password)
        assert weak.status_code == 422
        assert weak.json()["detail"]["code"] == "invalid_fields"
        assert words in weak.json()["detail"]["fields"]["password"]
        assert (await _accept(maya, token)).status_code == 200


async def test_a_name_is_needed_to_set_up(auth: AuthHarness) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("203.0.113.19") as maya:
        nameless = await _accept(maya, token, name="   ")
        assert nameless.status_code == 422
        assert "name" in nameless.json()["detail"]["fields"]


# --- the reset flow -------------------------------------------------------------------------


async def test_a_reset_sets_the_password_and_ends_every_other_session(
    auth: AuthHarness,
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("192.0.2.1") as laptop, auth.from_ip("192.0.2.2") as phone:
        assert (await _accept(laptop, token)).status_code == 200
        assert (await _password_sign_in(phone, MAYA, PASSWORD)).status_code == 200
        assert (await laptop.client.get("/api/auth/me")).status_code == 200
        assert (await phone.client.get("/api/auth/me")).status_code == 200

        first = await auth.post("/api/invites/reset", {"email": MAYA})
        reset = await auth.post("/api/invites/reset", {"email": MAYA})
        assert reset.status_code == 201, reset.text
        assert reset.json()["purpose"] == "reset"
        assert reset.json()["role"] is None
        # Only the newest reset link works.
        async with auth.from_ip("192.0.2.3") as tablet:
            assert (await _preview(tablet, _token(first.json()["url"]))).status_code == 404
            preview = (await _preview(tablet, _token(reset.json()["url"]))).json()
            assert preview["purpose"] == "reset"
            assert preview["email"] == MAYA
            done = await _accept(
                tablet, _token(reset.json()["url"]), name=None, email=None, password=NEW_PASSWORD
            )
            assert done.status_code == 200, done.text
            assert (await tablet.client.get("/api/auth/me")).status_code == 200

        assert (await laptop.client.get("/api/auth/me")).status_code == 401
        assert (await phone.client.get("/api/auth/me")).status_code == 401
        assert (await _password_sign_in(phone, MAYA, PASSWORD)).status_code == 400
        assert (await _password_sign_in(phone, MAYA, NEW_PASSWORD)).status_code == 200


async def test_reset_links_are_for_admins_and_existing_accounts(auth: AuthHarness) -> None:
    await _as_admin(auth)
    missing = await auth.post("/api/invites/reset", {"email": "nobody@example.org"})
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "no_account"


async def test_a_reset_link_cant_switch_on_a_disabled_account(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("192.0.2.4") as maya:
        await _accept(maya, token)
    reset = await auth.post("/api/invites/reset", {"email": MAYA})
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET disabled_at = now() WHERE email = :e"), {"e": MAYA}
        )
    async with auth.from_ip("192.0.2.5") as maya:
        refused = await _accept(
            maya, _token(reset.json()["url"]), name=None, email=None, password=NEW_PASSWORD
        )
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "account_disabled"
    assert (await auth.post("/api/invites/reset", {"email": MAYA})).status_code == 422


# --- password sign-in -----------------------------------------------------------------------


async def _maya_with_password(auth: AuthHarness) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("192.0.2.50") as maya:
        assert (await _accept(maya, token)).status_code == 200


async def test_wrong_password_and_unknown_address_get_one_answer(auth: AuthHarness) -> None:
    await _maya_with_password(auth)
    async with auth.from_ip("192.0.2.51") as browser:
        wrong = await _password_sign_in(browser, MAYA, NEW_PASSWORD)
        unknown = await _password_sign_in(browser, "nobody@example.org", NEW_PASSWORD)
        no_password = await _password_sign_in(browser, ADMIN, NEW_PASSWORD)
    for response in (wrong, unknown, no_password):
        assert response.status_code == 400
        assert response.json() == wrong.json()
    assert wrong.json()["detail"]["code"] == "invalid_credentials"


async def test_an_unknown_address_is_checked_against_the_dummy_hash(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _maya_with_password(auth)
    seen: list[str] = []
    real = hashing.verify_sync

    def spy(stored: str, password: str) -> bool:
        seen.append(stored)
        return real(stored, password)

    monkeypatch.setattr(hashing, "verify_sync", spy)
    async with auth.from_ip("192.0.2.52") as browser:
        await _password_sign_in(browser, "nobody@example.org", PASSWORD)
        await _password_sign_in(browser, ADMIN, PASSWORD)  # an account without a password
        await _password_sign_in(browser, MAYA, NEW_PASSWORD)
    assert seen[0] == hashing.dummy_hash()
    assert seen[1] == hashing.dummy_hash()
    assert seen[2] != hashing.dummy_hash()
    assert len(seen) == 3  # one Argon2 verification each, whatever the case


async def test_a_disabled_account_cant_sign_in_with_a_password(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _maya_with_password(auth)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET disabled_at = now() WHERE email = :e"), {"e": MAYA}
        )
    async with auth.from_ip("192.0.2.53") as browser:
        right = await _password_sign_in(browser, MAYA, PASSWORD)
        assert right.status_code == 403
        assert right.json()["detail"]["code"] == "account_disabled"
        wrong = await _password_sign_in(browser, MAYA, NEW_PASSWORD)
        assert wrong.status_code == 400  # not told it's disabled without the password


async def test_a_password_sign_in_rotates_the_session(auth: AuthHarness) -> None:
    await _maya_with_password(auth)
    async with auth.from_ip("192.0.2.54") as browser:
        await browser.sign_in(ADMIN)
        old = browser.client.cookies.get("pc_session")
        switched = await _password_sign_in(browser, MAYA, PASSWORD)
        assert switched.status_code == 200
        assert switched.json()["switched_from"] == "Root"
        assert browser.client.cookies.get("pc_session") != old


async def test_password_tries_are_limited_per_address_and_ip(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url,
        monkeypatch,
        PATHCREATORS_AUTH_PASSWORD_LIMIT_PER_EMAIL_IP="3",
        PATHCREATORS_AUTH_PASSWORD_LIMIT_PER_EMAIL="5",
        PATHCREATORS_AUTH_PASSWORD_LIMIT_PER_IP="100",
    ) as auth:
        await _maya_with_password(auth)
        async with auth.from_ip("192.0.2.60") as one, auth.from_ip("192.0.2.61") as two:
            for _ in range(3):
                assert (await _password_sign_in(one, MAYA, NEW_PASSWORD)).status_code == 400
            limited = await _password_sign_in(one, MAYA, PASSWORD)  # even the right one
            assert limited.status_code == 429
            assert limited.json()["detail"]["code"] == "rate_limited"
            # Another address from the same network is not affected.
            assert (await _password_sign_in(one, ADMIN, PASSWORD)).status_code == 400
            # From elsewhere the address still works, until its own cap across IPs (5 tries:
            # the 4th from `one` was refused before it counted for the address).
            assert (await _password_sign_in(two, MAYA, PASSWORD)).status_code == 200
            assert (await _password_sign_in(two, MAYA, NEW_PASSWORD)).status_code == 400
            assert (await _password_sign_in(two, MAYA, PASSWORD)).status_code == 429


async def test_the_per_ip_ceiling_counts_every_address(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        auth_harness(
            migrated_database_url, monkeypatch, PATHCREATORS_AUTH_PASSWORD_LIMIT_PER_IP="4"
        ) as auth,
        auth.from_ip("192.0.2.70") as venue,
    ):
        codes = [
            (await _password_sign_in(venue, f"p{i}@example.org", PASSWORD)).status_code
            for i in range(5)
        ]
    assert codes == [400, 400, 400, 400, 429]


async def test_the_default_limits_let_a_venue_sign_in_from_one_address(
    auth: AuthHarness,
) -> None:
    """R-14: the per-IP ceiling is sized for a whole venue behind one NAT address."""
    from pathcreators.security.passwords.settings import PasswordSettings

    limits = PasswordSettings()
    assert limits.auth_password_limit_per_ip >= 1000
    assert limits.auth_password_limit_per_email_ip <= 10
    assert limits.auth_password_limit_per_email <= 30


# --- roles and event-manager scoping --------------------------------------------------------


async def test_an_event_manager_link_grants_that_event_only(auth: AuthHarness) -> None:
    await _as_admin(auth)
    event = await _event(auth)
    one_event = await _make_one(
        auth, role="event-manager", event_id=str(event), email="sam@example.org"
    )
    everywhere = await _make_one(auth, role="event-manager", email="lee@example.org")
    async with auth.from_ip("192.0.2.80") as sam:
        preview = (await _preview(sam, one_event)).json()
        assert preview["role_label"] == "Organiser"
        assert preview["event_name"] == "Test event"
        user = (await _accept(sam, one_event, name="Sam", email="sam@example.org")).json()["user"]
        assert user["roles"] == ["participant"]
        assert user["event_roles"] == [{"event_id": str(event), "role": "event-manager"}]
    async with auth.from_ip("192.0.2.81") as lee:
        user = (await _accept(lee, everywhere, name="Lee", email="lee@example.org")).json()["user"]
        assert user["roles"] == ["event-manager", "participant"]
        assert "admin" not in user["roles"]


async def test_event_managers_make_participant_links_for_their_events_only(
    auth: AuthHarness,
) -> None:
    mine, theirs = await _event(auth), await _event(auth)
    async with auth.from_ip("192.0.2.90") as admin:
        await admin.sign_in(ADMIN)
        await _grant(auth, ADMIN, Role.ADMIN)
        admin_link = (
            await _make(admin, event_id=str(mine), role="event-manager", email="em@example.org")
        )[0]
        other_event_link = (await _make(admin, event_id=str(theirs)))[0]

    await auth.sign_in("sam@example.org")
    await _grant(auth, "sam@example.org", Role.EVENT_MANAGER, mine)

    ok = await auth.post("/api/invites", {"event_id": str(mine), "count": 2})
    assert ok.status_code == 201
    assert all(link["event_id"] == str(mine) for link in ok.json()["links"])

    assert (await auth.post("/api/invites", {"event_id": str(theirs)})).status_code == 403
    manager = await auth.post("/api/invites", {"event_id": str(mine), "role": "event-manager"})
    assert manager.status_code == 403
    no_event = await auth.post("/api/invites", {})
    assert no_event.status_code == 422
    assert "event_id" in no_event.json()["detail"]["fields"]
    # A reset link needs the event, and never reaches an admin (#18; more in the test below).
    assert (await auth.post("/api/invites/reset", {"email": ADMIN})).status_code == 422
    assert (
        await auth.post("/api/invites/reset", {"email": ADMIN, "event_id": str(mine)})
    ).status_code == 404

    listing = await auth.client.get("/api/invites")
    assert listing.status_code == 200
    assert listing.json()["can_make_manager_links"] is False
    seen = {link["id"] for link in listing.json()["links"]}
    assert seen == {link["id"] for link in ok.json()["links"]}
    assert admin_link["id"] not in seen  # an event-manager link stays with admins
    assert other_event_link["id"] not in seen
    assert (
        await auth.client.get("/api/invites", params={"event_id": str(theirs)})
    ).status_code == 403

    assert (await auth.post(f"/api/invites/{other_event_link['id']}/revoke")).status_code == 404
    assert (await auth.post(f"/api/invites/{admin_link['id']}/revoke")).status_code == 404
    mine_link = ok.json()["links"][0]["id"]
    assert (await auth.post(f"/api/invites/{mine_link}/revoke")).status_code == 200


async def test_event_managers_make_reset_links_for_their_participants_only(
    auth: AuthHarness,
) -> None:
    """#18: the same check as their participant links: their event, participants only; never
    an admin, another event's participant or an event manager. Every refusal reads the same,
    so the form says nothing about who has an account."""
    mine, theirs = await _event(auth), await _event(auth)
    lee = "lee@example.org"
    other_manager = "olga@example.org"
    async with auth.from_ip("192.0.2.170") as admin:
        await admin.sign_in(ADMIN)
        await _grant(auth, ADMIN, Role.ADMIN)
        for_mine = await _make_one(admin, event_id=str(mine), email=MAYA)
        for_theirs = await _make_one(admin, event_id=str(theirs), email=lee)
    async with auth.from_ip("192.0.2.171") as maya:
        assert (await _accept(maya, for_mine)).status_code == 200
    async with auth.from_ip("192.0.2.172") as person:
        assert (await _accept(person, for_theirs, email=lee)).status_code == 200
    async with auth.from_ip("192.0.2.173") as olga:
        await olga.sign_in(other_manager)
    await _grant(auth, other_manager, Role.EVENT_MANAGER, mine)

    await auth.sign_in("sam@example.org")
    await _grant(auth, "sam@example.org", Role.EVENT_MANAGER, mine)

    made = await auth.post("/api/invites/reset", {"email": MAYA, "event_id": str(mine)})
    assert made.status_code == 201, made.text
    assert made.json()["purpose"] == "reset"
    async with auth.from_ip("192.0.2.174") as maya:
        done = await _accept(
            maya, _token(made.json()["url"]), name=None, email=None, password=NEW_PASSWORD
        )
        assert done.status_code == 200

    # Not their event.
    elsewhere = await auth.post("/api/invites/reset", {"email": MAYA, "event_id": str(theirs)})
    assert elsewhere.status_code == 403
    # Another event's participant, an admin, another event manager, nobody: one answer.
    answers = [
        await auth.post("/api/invites/reset", {"email": email, "event_id": str(mine)})
        for email in (lee, ADMIN, other_manager, "nobody@example.org")
    ]
    assert {a.status_code for a in answers} == {404}
    assert len({a.json()["detail"]["message"] for a in answers}) == 1
    assert "no participant of this event" in answers[0].json()["detail"]["message"]


async def _manager_and_participant(
    auth: AuthHarness, ip: str
) -> tuple[uuid.UUID, uuid.UUID, AuthHarness]:
    """Two events; Maya set up for ``mine`` with an admin's participant link; Sam manages
    ``mine`` and is signed in on ``auth``. Returns (mine, theirs, auth)."""
    mine, theirs = await _event(auth), await _event(auth)
    async with auth.from_ip(f"{ip}0") as admin:
        await admin.sign_in(ADMIN)
        await _grant(auth, ADMIN, Role.ADMIN)
        for_mine = await _make_one(admin, event_id=str(mine), email=MAYA)
    async with auth.from_ip(f"{ip}1") as maya:
        assert (await _accept(maya, for_mine)).status_code == 200
    await auth.sign_in("sam@example.org")
    await _grant(auth, "sam@example.org", Role.EVENT_MANAGER, mine)
    return mine, theirs, auth


async def _join_other_event(auth: AuthHarness, engine: AsyncEngine, event: uuid.UUID) -> None:
    """Maya takes part in ``event`` too (a participant link for it, used by her account)."""
    async with auth.from_ip("192.0.2.199") as admin:
        await admin.sign_in(ADMIN)
        link = (await _make(admin, event_id=str(event)))[0]["id"]
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE invite_links SET used_at = now(), used_by_user_id ="
                " (SELECT id FROM users WHERE email = :e) WHERE id = :l"
            ),
            {"e": MAYA, "l": link},
        )


async def _reset_for_maya(auth: AuthHarness, event: uuid.UUID) -> str:
    made = await auth.post("/api/invites/reset", {"email": MAYA, "event_id": str(event)})
    assert made.status_code == 201, made.text
    return _token(made.json()["url"])


async def _use_reset(auth: AuthHarness, ip: str, token: str) -> Response:
    async with auth.from_ip(ip) as browser:
        return await _accept(browser, token, name=None, email=None, password=NEW_PASSWORD)


async def test_a_managers_reset_link_stops_once_the_person_holds_a_role(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    """Security review #1: checked again when the link is used, under the account lock. A
    manager holding a link while an admin promotes the person can't set the new admin's
    password (here the grant is written straight to the table, so only the use-time check is
    tested)."""
    mine, _, _ = await _manager_and_participant(auth, "192.0.2.20")
    token = await _reset_for_maya(auth, mine)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO role_grants (id, user_id, role) SELECT gen_random_uuid(), id, 'admin'"
                " FROM users WHERE email = :e"
            ),
            {"e": MAYA},
        )
    used = await _use_reset(auth, "192.0.2.205", token)
    assert used.status_code == 404
    assert used.json()["detail"]["code"] == "invalid_invite"
    async with auth.from_ip("192.0.2.206") as maya:
        # Her own password still works; the manager's link set nothing.
        assert (await _password_sign_in(maya, MAYA, PASSWORD)).status_code == 200


async def test_every_grant_revokes_open_reset_links(auth: AuthHarness, engine: AsyncEngine) -> None:
    """Security review #1: ``grant_role`` (the CLI, the People page, every path) revokes the
    reset links still open for the address."""
    mine, _, _ = await _manager_and_participant(auth, "192.0.2.21")
    await _reset_for_maya(auth, mine)
    async with _database(auth).session() as db:
        user = await find_user_by_email(db, MAYA)
        assert user is not None
        await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=mine)
        await db.commit()
    still_open = await _scalar(
        engine,
        "SELECT count(*) FROM invite_links WHERE purpose = 'reset' AND email = :e"
        " AND used_at IS NULL AND revoked_at IS NULL",
        e=MAYA,
    )
    assert still_open == 0


async def test_a_manager_cant_reset_someone_who_is_also_in_another_event(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    """Security review #3: every event the person takes part in must be one the manager
    manages, when the link is made and again when it is used; the same answer as for anyone
    else they can't reset."""
    mine, theirs, _ = await _manager_and_participant(auth, "192.0.2.22")
    token = await _reset_for_maya(auth, mine)  # only in Sam's event so far: fine
    await _join_other_event(auth, engine, theirs)
    await auth.sign_in("sam@example.org")
    refused = await auth.post("/api/invites/reset", {"email": MAYA, "event_id": str(mine)})
    nobody = await auth.post(
        "/api/invites/reset", {"email": "nobody@example.org", "event_id": str(mine)}
    )
    assert refused.status_code == nobody.status_code == 404
    assert refused.json()["detail"]["message"] == nobody.json()["detail"]["message"]
    # The link made before she joined the other event doesn't work now either.
    assert (await _use_reset(auth, "192.0.2.225", token)).status_code == 404


async def test_a_password_set_through_a_managers_reset_link_blocks_a_grant(
    auth: AuthHarness,
) -> None:
    """Security review #2: the manager may know a password set with their link, so a role is
    refused for that account unless the admin wipes it first (the threat model, reclaim.py)."""
    mine, _, _ = await _manager_and_participant(auth, "192.0.2.23")
    async with auth.from_ip("192.0.2.234") as maya:
        await maya.sign_in(MAYA)  # her address proven by email: no invite taint left
    await auth.sign_in("sam@example.org")
    token = await _reset_for_maya(auth, mine)
    assert (await _use_reset(auth, "192.0.2.235", token)).status_code == 200
    async with auth.from_ip("192.0.2.236") as admin:
        await admin.sign_in(ADMIN)
        await admin.refresh_csrf()
        listed = (await admin.client.get("/api/admin/people", params={"search": MAYA})).json()
        assert listed["people"][0]["invite_unproven"] is True
        grant = {"email": MAYA, "role": "event-manager", "event_id": str(mine)}
        refused = await admin.post("/api/admin/people/grants", grant)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "account_unproven"
        # Signing in by email can't help here (her address is proven): the message says so,
        # and points the admin at "Remove password and give role" (#6).
        message = refused.json()["detail"]["message"]
        assert "organiser's reset link" in message
        assert "Signing in by email won't change that" in message
        assert "sign in with an email link or code first" not in message
        assert '"Remove password and give role"' in message
        wiped = await admin.post("/api/admin/people/grants", {**grant, "reclaim": True})
        assert wiped.status_code == 200, wiped.text
        assert (wiped.json()["wiped"], wiped.json()["granted"]) == (True, True)
    async with auth.from_ip("192.0.2.237") as manager_guess:
        # The password the manager's link set is gone.
        assert (await _password_sign_in(manager_guess, MAYA, NEW_PASSWORD)).status_code == 400


async def _maya_reset_by_her_manager(auth: AuthHarness, ip: str) -> uuid.UUID:
    """Maya (address proven by email) gets a new password through Sam's reset link."""
    mine, _, _ = await _manager_and_participant(auth, ip)
    async with auth.from_ip(f"{ip}4") as maya:
        await maya.sign_in(MAYA)
    await auth.sign_in("sam@example.org")
    token = await _reset_for_maya(auth, mine)
    assert (await _use_reset(auth, f"{ip}5", token)).status_code == 200
    return mine


async def _grant_maya(auth: AuthHarness, ip: str, event: uuid.UUID) -> Response:
    async with auth.from_ip(ip) as admin:
        await admin.sign_in(ADMIN)
        await admin.refresh_csrf()
        return await admin.post(
            "/api/admin/people/grants",
            {"email": MAYA, "role": "event-manager", "event_id": str(event)},
        )


async def test_a_hash_upgrade_at_sign_in_keeps_the_managers_reset_taint(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review follow-up: the password's source is stored, and a rehash (stronger Argon2
    parameters, at sign-in) changes only the hash, never where the password came from."""
    mine = await _maya_reset_by_her_manager(auth, "192.0.2.24")
    monkeypatch.setattr(passwords_router, "needs_rehash", lambda _stored: True)
    async with auth.from_ip("192.0.2.246") as maya:
        assert (await _password_sign_in(maya, MAYA, NEW_PASSWORD)).status_code == 200
    refused = await _grant_maya(auth, "192.0.2.247", mine)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "account_unproven"


async def test_a_new_password_from_an_admins_reset_link_clears_the_taint(
    auth: AuthHarness,
) -> None:
    """There is no self-service password change: a new password the person chooses through an
    admin's reset link replaces the manager-set one, and its taint with it."""
    mine = await _maya_reset_by_her_manager(auth, "192.0.2.25")
    async with auth.from_ip("192.0.2.256") as admin:
        await admin.sign_in(ADMIN)
        await admin.refresh_csrf()
        made = await admin.post("/api/invites/reset", {"email": MAYA})
        assert made.status_code == 201, made.text
    async with auth.from_ip("192.0.2.257") as maya:
        again = await _accept(
            maya, _token(made.json()["url"]), name=None, email=None, password=PASSWORD
        )
        assert again.status_code == 200
    assert (await _grant_maya(auth, "192.0.2.258", mine)).status_code == 200


async def test_a_link_for_a_missing_event_is_refused(auth: AuthHarness) -> None:
    await _as_admin(auth)
    response = await auth.post("/api/invites", {"event_id": str(uuid.uuid4())})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "event_not_found"


# --- CSRF, audit, logs ----------------------------------------------------------------------


async def test_every_form_needs_the_csrf_token(auth: AuthHarness) -> None:
    await _as_admin(auth)
    token = await _make_one(auth)
    for url, body in (
        ("/api/auth/invite/preview", {"token": token}),
        ("/api/auth/invite/accept", {"token": token, "password": PASSWORD}),
        ("/api/auth/sign-in/password", {"email": MAYA, "password": PASSWORD}),
        ("/api/invites", {}),
        ("/api/invites/reset", {"email": ADMIN}),
    ):
        missing = await auth.client.post(url, json=body)
        assert missing.status_code == 403, url
        assert missing.json()["detail"]["code"] == "csrf_failed"
        cross_site = await auth.client.post(
            url,
            json=body,
            headers={"X-CSRF-Token": auth.csrf, "Sec-Fetch-Site": "cross-site"},
        )
        assert cross_site.status_code == 403, url


async def test_links_made_used_and_revoked_are_audited(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    links = await _make(auth, count=2, email=None)
    async with auth.from_ip("192.0.2.100") as maya:
        await _accept(maya, _token(links[0]["url"]))
    await auth.post(f"/api/invites/{links[1]['id']}/revoke")
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT action, actor_type, target_id, details::text FROM audit_events "
                    "WHERE target_type = 'invite_link' AND target_id IN (:a, :b) ORDER BY seq"
                ),
                {"a": links[0]["id"], "b": links[1]["id"]},
            )
        ).all()
    actions = [r.action for r in rows]
    assert actions.count("invite.created") == 2
    assert actions.count("invite.used") == 1
    assert actions.count("invite.revoked") == 1
    dumped = repr(rows)
    for link in links:
        assert _token(link["url"]) not in dumped
    assert PASSWORD not in dumped
    assert MAYA not in dumped


class _Recorder:
    """Stands in for a module's structlog logger and keeps every call."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, level: str) -> Any:
        def record(event: str, **fields: Any) -> None:
            self.calls.append(f"{level} {event} {fields!r}")

        return record


async def test_no_token_or_password_reaches_the_logs(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    recorder = _Recorder()
    for module in (invites_router, passwords_router, auth_router, invites_service):
        monkeypatch.setattr(module, "log", recorder, raising=False)
    caplog.set_level(logging.DEBUG)
    await _as_admin(auth)
    token = await _make_one(auth)
    reset_token = ""
    with structlog.testing.capture_logs() as captured:
        async with auth.from_ip("192.0.2.110") as maya:
            await _preview(maya, token)
            await _accept(maya, token, password="short")  # refused: policy
            await _accept(maya, token)
            await maya.post("/api/auth/sign-out")
            await _password_sign_in(maya, MAYA, NEW_PASSWORD)  # wrong
            await _password_sign_in(maya, MAYA, PASSWORD)  # right
        reset_token = _token((await auth.post("/api/invites/reset", {"email": MAYA})).json()["url"])
        async with auth.from_ip("192.0.2.111") as maya:
            await _accept(maya, reset_token, name=None, email=None, password=NEW_PASSWORD)

    everything = "\n".join(
        [*recorder.calls, *(repr(c) for c in captured), *(r.getMessage() for r in caplog.records)]
    )
    assert "auth.invite.used" in everything  # the log was captured at all
    assert "auth.sign_in.password_failed" in everything
    for secret in (token, reset_token, PASSWORD, NEW_PASSWORD, "short"):
        assert secret not in everything
    assert MAYA not in everything  # addresses are logged as a keyed reference only


async def test_old_links_are_deleted_by_the_retention_policy(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    from datetime import UTC, datetime

    from pathcreators.security.invites.personal_data import delete_old_links

    await _as_admin(auth)
    await _make(auth, count=2)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE invite_links SET expires_at = now() - interval '31 days' "
                "WHERE id = (SELECT id FROM invite_links LIMIT 1)"
            )
        )
    async with _database(auth).session() as db:
        assert await delete_old_links(db, datetime.now(UTC)) == 1
        await db.commit()
    assert await _scalar(engine, "SELECT count(*) FROM invite_links") == 1


async def test_the_export_says_a_password_is_set_and_erasure_removes_locked_links(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    from pathcreators.security.invites.personal_data import erase_invites, export_invites

    await _as_admin(auth)
    token = await _make_one(auth, email=MAYA)
    async with auth.from_ip("192.0.2.120") as maya:
        user_id = uuid.UUID((await _accept(maya, token, email=None)).json()["user"]["id"])
    async with _database(auth).session() as db:
        exported = await export_invites(db, user_id)
        assert exported["password"]["set"] is True
        assert exported["invite_links"][0]["locked_to_your_address"] is True
        assert "hash" not in repr(exported)
        assert await erase_invites(db, user_id) == 1
        await db.commit()
    assert await _scalar(engine, "SELECT count(*) FROM invite_links") == 0


# --- unlocked links: vouched, not verified; the address's owner reclaims (no pre-hijacking) ---


async def _identity_state(engine: AsyncEngine, email: str) -> str:
    return str(
        await _scalar(
            engine,
            "SELECT email_verified::text || ' ' || coalesce(email_verified_via, '-') || ' ' "
            "|| coalesce(email_vouched_via, '-') FROM user_identities WHERE subject = :e",
            e=email,
        )
    )


async def test_a_locked_link_verifies_the_address_it_names(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await _as_admin(auth)
    token = await _make_one(auth, email=MAYA)
    async with auth.from_ip("192.0.2.130") as maya:
        assert (await _accept(maya, token, email=None)).status_code == 200
    assert await _identity_state(engine, MAYA) == "true invite -"


async def test_an_event_manager_link_must_name_an_address(auth: AuthHarness) -> None:
    await _as_admin(auth)
    unlocked = await auth.post("/api/invites", {"role": "event-manager"})
    assert unlocked.status_code == 422
    assert "email" in unlocked.json()["detail"]["fields"]


async def _squatter_with_builder_token(
    auth: AuthHarness, engine: AsyncEngine
) -> tuple[AuthHarness, uuid.UUID]:
    """Someone opens an unlocked link and types Maya's address. Returns their browser (still
    open) and the account id; the account also gets a live builder token."""
    await _as_admin(auth)
    token = await _make_one(auth)
    squatter_cm = auth.from_ip("198.51.100.66")
    squatter = await squatter_cm.__aenter__()
    auth.app.state.test_squatter_cm = squatter_cm
    made = await _accept(squatter, token, name="Not Maya", email=MAYA, password=PASSWORD)
    assert made.status_code == 200
    user_id = uuid.UUID(made.json()["user"]["id"])
    event = await _event(auth)
    team = uuid.uuid4()
    async with engine.begin() as conn:
        # The squatter's own team: it stays with the account, which becomes the owner's.
        await conn.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status) "
                "VALUES (:t, :e, :n, :u, 'approved')"
            ),
            {"t": team, "e": event, "n": f"Squat {team.hex[:6]}", "u": user_id},
        )
        await conn.execute(
            text(
                "INSERT INTO builder_tokens (id, token_hash, user_id, team_id, event_id, "
                "client_name, expires_at) VALUES (gen_random_uuid(), :h, :u, :t, "
                ":e, 'Creator test', now() + interval '1 day')"
            ),
            {"h": uuid.uuid4().bytes * 2, "u": user_id, "t": team, "e": event},
        )
    return squatter, user_id


async def test_unlocked_setup_is_vouched_and_can_register_a_team(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    from pathcreators.domain.teams.service import _require_confirmed_email

    await _as_admin(auth)
    token = await _make_one(auth)
    async with auth.from_ip("192.0.2.131") as maya:
        user_id = uuid.UUID((await _accept(maya, token)).json()["user"]["id"])
    assert await _identity_state(engine, MAYA) == "false - invite"
    async with _database(auth).session() as db:
        await _require_confirmed_email(db, user_id)  # R-13 lets a vouched account register


async def test_the_address_owner_reclaims_an_account_set_up_with_their_address(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    try:
        squatter, user_id = await _squatter_with_builder_token(auth, engine)
        assert (await squatter.client.get("/api/auth/me")).status_code == 200

        async with auth.from_ip("203.0.113.200") as owner:
            reclaimed = await owner.sign_in(MAYA)  # the magic code proves the address
            body = reclaimed.json()
            assert body["password_removed"] is True
            assert body["user"]["id"] == str(user_id)  # the account (and its teams) is theirs
            assert (await owner.client.get("/api/auth/me")).status_code == 200

        # The squatter is out: session ended, password gone, builder token revoked.
        assert (await squatter.client.get("/api/auth/me")).status_code == 401
        assert (await _password_sign_in(squatter, MAYA, PASSWORD)).status_code == 400
    finally:
        await auth.app.state.test_squatter_cm.__aexit__(None, None, None)
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
    assert (
        await _scalar(
            engine, "SELECT revoked_reason FROM builder_tokens WHERE user_id = :u", u=user_id
        )
        == "account_reclaimed"
    )
    assert await _identity_state(engine, MAYA) == "true email invite"
    details = await _scalar(
        engine,
        "SELECT details::text FROM audit_events WHERE action = 'account.reclaimed_by_email_owner' "
        "AND target_id = :u",
        u=str(user_id),
    )
    assert details is not None
    assert '"invite_login_removed": true' in details
    assert '"builder_tokens_revoked": 1' in details

    # Signing in again by email changes nothing more.
    async with auth.from_ip("203.0.113.201") as owner:
        assert (await owner.sign_in(MAYA)).json()["password_removed"] is False


async def test_an_email_verified_account_is_never_reclaimed(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    """Proven by email once, an account keeps its password and sessions on later sign-ins
    (a reset link sets that password; only an invite-tainted account is reclaimed)."""
    await _as_admin(auth)
    async with auth.from_ip("192.0.2.140") as maya:
        await maya.sign_in(MAYA)
    reset = await auth.post("/api/invites/reset", {"email": MAYA})
    async with auth.from_ip("192.0.2.142") as maya:
        assert (
            await _accept(maya, _token(reset.json()["url"]), name=None, email=None)
        ).status_code == 200
        async with auth.from_ip("192.0.2.141") as other_device:
            assert (await other_device.sign_in(MAYA)).json()["password_removed"] is False
        assert (await maya.client.get("/api/auth/me")).status_code == 200
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 1


async def test_a_reclaim_and_a_password_sign_in_at_once_leave_the_squatter_out(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    """Whichever commits first, the squatter ends with no live session and no password."""
    try:
        squatter, _ = await _squatter_with_builder_token(auth, engine)
        await squatter.post("/api/auth/sign-out")
        async with auth.from_ip("203.0.113.210") as owner, auth.from_ip("198.51.100.67") as again:
            await owner.refresh_csrf()
            await owner.start(MAYA)
            code = owner.code_for(MAYA)
            await again.refresh_csrf()
            results = await asyncio.gather(
                owner.post("/api/auth/sign-in/code", {"email": MAYA, "code": code}),
                again.post("/api/auth/sign-in/password", {"email": MAYA, "password": PASSWORD}),
            )
            assert results[0].status_code == 200
            assert results[0].json()["password_removed"] is True
            assert results[1].status_code in (200, 400)
            assert (await again.client.get("/api/auth/me")).status_code == 401
            assert (await owner.client.get("/api/auth/me")).status_code == 200
    finally:
        await auth.app.state.test_squatter_cm.__aexit__(None, None, None)
    assert await _scalar(engine, "SELECT count(*) FROM user_passwords") == 0
    assert (
        await _scalar(
            engine, "SELECT count(*) FROM auth_sessions WHERE issuer <> 'pathcreators:email'"
        )
        == 0
    )


async def test_a_password_checked_just_before_a_reclaim_no_longer_signs_in(
    auth: AuthHarness, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deterministic half of the race: the squatter's password is verified, then the
    owner reclaims (and commits) before the squatter's session starts. The re-check under
    the account lock refuses the sign-in."""
    from pathcreators.security.invites.reclaim import reclaim_for_email_owner

    try:
        squatter, _ = await _squatter_with_builder_token(auth, engine)
        await squatter.post("/api/auth/sign-out")
        real_verify = hashing.verify_password

        async def verify_then_reclaim(stored: str | None, password: str) -> bool:
            ok = await real_verify(stored, password)
            async with _database(auth).session() as db:
                assert await reclaim_for_email_owner(db, MAYA)
                await db.commit()
            return ok

        monkeypatch.setattr(passwords_router, "verify_password", verify_then_reclaim)
        late = await _password_sign_in(squatter, MAYA, PASSWORD)
        assert late.status_code == 400
        assert (await squatter.client.get("/api/auth/me")).status_code == 401
    finally:
        await auth.app.state.test_squatter_cm.__aexit__(None, None, None)


async def test_event_managers_cant_tell_which_addresses_have_accounts(auth: AuthHarness) -> None:
    """A locked link for an address with an account gets the same answer as for one without;
    using it is still refused. Admins keep the helpful 409."""
    event = await _event(auth)
    async with auth.from_ip("192.0.2.160") as existing:
        await existing.sign_in(MAYA)
    async with auth.from_ip("192.0.2.161") as admin:
        await admin.sign_in(ADMIN)
        await _grant(auth, ADMIN, Role.ADMIN)
        told = await admin.post("/api/invites", {"event_id": str(event), "email": MAYA})
        assert told.status_code == 409
        assert told.json()["detail"]["code"] == "account_exists"

    await auth.sign_in("sam@example.org")
    await _grant(auth, "sam@example.org", Role.EVENT_MANAGER, event)
    taken = await auth.post("/api/invites", {"event_id": str(event), "email": MAYA})
    free = await auth.post("/api/invites", {"event_id": str(event), "email": "nobody@example.org"})
    assert taken.status_code == free.status_code == 201
    assert set(taken.json()["links"][0]) == set(free.json()["links"][0])
    assert taken.json()["links"][0]["status"] == free.json()["links"][0]["status"] == "open"

    async with auth.from_ip("192.0.2.162") as holder:
        refused = await _accept(holder, _token(taken.json()["links"][0]["url"]), email=None)
        assert refused.status_code == 409
        assert "Sign in instead" in refused.json()["detail"]["message"]
