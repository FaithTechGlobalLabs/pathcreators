"""Sign-in by email link and code, end to end against Postgres (E04.S1.T2, ADR-006)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.db._auth_support import AuthHarness, auth_harness

EMAIL = "maya.cohen@example.org"


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        await harness.refresh_csrf()
        yield harness


async def _scalar(engine: AsyncEngine, sql: str, **params: object) -> object:
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar()


# --- the happy paths --------------------------------------------------------------------


async def test_code_sign_in_creates_the_account_on_first_use(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    response = await auth.start("  Maya.Cohen@Example.org ")
    assert response.status_code == 202
    assert response.json() == {"status": "check_email"}

    mail = auth.last_mail(EMAIL)
    code = auth.code_for(EMAIL)
    assert mail.subject == f"{code} is your PathCreators sign-in code"  # code shows in previews
    assert code in mail.text
    assert mail.html is not None
    assert code in mail.html
    assert "15 minutes" in mail.text

    signed_in = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code})
    assert signed_in.status_code == 200
    body = signed_in.json()
    assert body["authenticated"] is True
    assert body["user"]["email"] == EMAIL
    assert body["user"]["display_name"] == "Maya Cohen"
    assert body["user"]["roles"] == ["participant"]

    me = await auth.client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == body["user"]["id"]
    assert await _scalar(engine, "SELECT count(*) FROM users") == 1
    assert (
        await _scalar(engine, "SELECT issuer || ' ' || subject FROM user_identities")
        == f"pathcreators:email {EMAIL}"
    )


async def test_the_same_person_gets_the_same_account_next_time(auth: AuthHarness) -> None:
    first = (await auth.sign_in(EMAIL)).json()["user"]["id"]
    await auth.post("/api/auth/sign-out")
    second = (await auth.sign_in(EMAIL.upper())).json()["user"]["id"]
    assert first == second


async def test_link_sign_in_works_once(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    token = auth.token_for(EMAIL)
    assert auth.last_mail(EMAIL).text.count("http://127.0.0.1:5173/sign-in/link#token=") == 1

    ok = await auth.post("/api/auth/sign-in/link", {"token": token})
    assert ok.status_code == 200
    assert ok.json()["user"]["email"] == EMAIL

    await auth.post("/api/auth/sign-out")
    again = await auth.post("/api/auth/sign-in/link", {"token": token})
    assert again.status_code == 400
    assert again.json()["detail"]["code"] == "invalid_link"


async def test_opening_the_link_never_signs_in_by_itself(auth: AuthHarness) -> None:
    """Mail scanners prefetch links with GET. The token is in the URL fragment (never sent
    to a server), and the API only accepts it by POST from the confirm page."""
    await auth.start(EMAIL)
    token = auth.token_for(EMAIL)
    prefetch = await auth.client.get(f"/api/auth/sign-in/link?token={token}")
    assert prefetch.status_code == 405
    assert (await auth.post("/api/auth/sign-in/link", {"token": token})).status_code == 200


async def test_using_the_link_also_burns_the_code(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    code, token = auth.code_for(EMAIL), auth.token_for(EMAIL)
    assert (await auth.post("/api/auth/sign-in/link", {"token": token})).status_code == 200
    await auth.post("/api/auth/sign-out")
    late = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code})
    assert late.status_code == 400
    assert late.json()["detail"]["code"] == "invalid_code"


async def test_using_the_code_also_burns_the_link(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    code, token = auth.code_for(EMAIL), auth.token_for(EMAIL)
    ok = await auth.post(
        "/api/auth/sign-in/code", {"email": EMAIL, "code": f" {code[:3]} {code[3:]} "}
    )
    assert ok.status_code == 200  # spaces people type are fine
    await auth.post("/api/auth/sign-out")
    late = await auth.post("/api/auth/sign-in/link", {"token": token})
    assert late.status_code == 400


async def test_next_path_comes_back_after_sign_in_but_never_off_site(auth: AuthHarness) -> None:
    await auth.post("/api/auth/sign-in", {"email": EMAIL, "next": "/device?code=KQ7M"})
    ok = await auth.post("/api/auth/sign-in/link", {"token": auth.token_for(EMAIL)})
    assert ok.json()["next"] == "/device?code=KQ7M"

    await auth.post("/api/auth/sign-out")
    await auth.post("/api/auth/sign-in", {"email": EMAIL, "next": "//evil.example/x"})
    ok = await auth.post("/api/auth/sign-in/link", {"token": auth.token_for(EMAIL)})
    assert ok.json()["next"] is None


# --- single use, expiry, hashing --------------------------------------------------------


async def test_a_new_email_replaces_the_earlier_one(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    old_code, old_token = auth.code_for(EMAIL), auth.token_for(EMAIL)
    await auth.start(EMAIL)
    new_code = auth.code_for(EMAIL)
    assert (await auth.post("/api/auth/sign-in/link", {"token": old_token})).status_code == 400
    if old_code != new_code:
        old = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": old_code})
        assert old.status_code == 400
    assert (
        await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": new_code})
    ).status_code == 200


async def test_links_and_codes_expire_after_15_minutes(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await auth.start(EMAIL)
    lifetime = await _scalar(
        engine,
        "SELECT extract(epoch FROM expires_at - created_at) FROM auth_sign_in_challenges",
    )
    assert lifetime is not None
    assert 890 <= float(str(lifetime)) <= 900

    code, token = auth.code_for(EMAIL), auth.token_for(EMAIL)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE auth_sign_in_challenges SET expires_at = now() - interval '1 second'")
        )
    assert (
        await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code})
    ).status_code == 400
    assert (await auth.post("/api/auth/sign-in/link", {"token": token})).status_code == 400


async def test_tokens_and_codes_are_stored_only_as_hashes(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await auth.start(EMAIL)
    code, token = auth.code_for(EMAIL), auth.token_for(EMAIL)
    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT * FROM auth_sign_in_challenges"))).mappings().one()
    stored = b"".join(v for v in row.values() if isinstance(v, bytes))
    as_text = " ".join(str(v) for v in row.values())
    assert len(row["link_token_hash"]) == 32
    assert len(row["code_hash"]) == 32
    assert token.encode() not in stored
    assert code.encode() not in stored
    assert token not in as_text
    assert code not in as_text


async def test_wrong_codes_from_one_place_stop_there_but_the_link_still_works(
    auth: AuthHarness,
) -> None:
    await auth.start(EMAIL)
    code = auth.code_for(EMAIL)
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    limit = auth.runtime.config.code_limit_per_email_ip
    reasons = []
    for _ in range(limit + 1):
        r = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": wrong})
        reasons.append(r.json()["detail"]["code"])
    assert reasons == ["invalid_code"] * limit + ["too_many_attempts"]
    right = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code})
    assert right.json()["detail"]["code"] == "too_many_attempts"  # from this IP, for now
    # The owner, elsewhere, still signs in with the code...
    async with auth.from_ip("198.51.100.7") as owner:
        ok = await owner.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code})
        assert ok.status_code == 200


async def test_guessing_from_many_places_never_locks_out_the_link(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    code, token = auth.code_for(EMAIL), auth.token_for(EMAIL)
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    cap = auth.runtime.config.code_max_attempts
    for i in range(cap):
        async with auth.from_ip(f"203.0.113.{i + 1}") as attacker:
            r = await attacker.post("/api/auth/sign-in/code", {"email": EMAIL, "code": wrong})
            assert r.status_code == 400
    # This email's code has had its share of guesses, even the right one is refused now...
    async with auth.from_ip("198.51.100.7") as owner:
        late = await owner.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code})
        assert late.json()["detail"]["code"] == "invalid_code"
        # ...but its link still signs the owner in.
        assert (await owner.post("/api/auth/sign-in/link", {"token": token})).status_code == 200


async def test_code_attempts_are_capped_per_address_across_emails(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url, monkeypatch, PATHCREATORS_AUTH_CODE_LIMIT_PER_EMAIL="4"
    ) as auth:
        await auth.refresh_csrf()
        for i in range(2):
            async with auth.from_ip(f"203.0.113.{i + 1}") as attacker:
                await attacker.start(EMAIL)  # fresh emails don't reset the count
                for _ in range(2):
                    await attacker.post(
                        "/api/auth/sign-in/code", {"email": EMAIL, "code": "000000"}
                    )
        await auth.start(EMAIL)
        r = await auth.post(
            "/api/auth/sign-in/code", {"email": EMAIL, "code": auth.code_for(EMAIL)}
        )
        assert r.json()["detail"]["code"] == "too_many_attempts"
        # The link in the newest email still works.
        assert (
            await auth.post("/api/auth/sign-in/link", {"token": auth.token_for(EMAIL)})
        ).status_code == 200


async def test_two_clicks_at_once_sign_in_exactly_once(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    token = auth.token_for(EMAIL)
    results = await asyncio.gather(
        *(auth.post("/api/auth/sign-in/link", {"token": token}) for _ in range(4))
    )
    assert sorted(r.status_code for r in results) == [200, 400, 400, 400]


async def test_the_same_code_submitted_twice_at_once_signs_in_once(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    code = auth.code_for(EMAIL)
    results = await asyncio.gather(
        *(auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": code}) for _ in range(3))
    )
    assert sorted(r.status_code for r in results) == [200, 400, 400]


# --- rate limits and enumeration --------------------------------------------------------


async def test_the_answer_never_reveals_whether_an_account_exists(auth: AuthHarness) -> None:
    await auth.sign_in(EMAIL)  # EMAIL now has an account
    await auth.post("/api/auth/sign-out")
    await auth.refresh_csrf()
    limit = auth.runtime.config.start_limit_per_email_ip
    for _ in range(limit):
        await auth.start("busy@example.org")  # busy@ is now rate limited from here

    def shape(response: object) -> tuple[int, str, str | None]:
        from httpx2 import Response

        assert isinstance(response, Response)
        return response.status_code, response.text, response.headers.get("content-type")

    known = shape(await auth.start(EMAIL))
    unknown = shape(await auth.start("nobody-yet@example.org"))
    limited = shape(await auth.start("busy@example.org"))
    assert known == unknown == limited == (202, '{"status":"check_email"}', "application/json")
    assert len([m for m in auth.outbox if m.to == "busy@example.org"]) == limit


async def test_emails_per_address_are_limited_per_requester(auth: AuthHarness) -> None:
    limit = auth.runtime.config.start_limit_per_email_ip
    for _ in range(limit + 3):
        assert (await auth.start(EMAIL)).status_code == 202
    assert len(auth.outbox) == limit
    # Someone flooding requests for your address doesn't stop yours:
    async with auth.from_ip("198.51.100.7") as owner:
        await owner.start(EMAIL)
    assert len(auth.outbox) == limit + 1


async def test_emails_per_address_have_a_global_cap(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url, monkeypatch, PATHCREATORS_AUTH_START_LIMIT_PER_EMAIL="3"
    ) as auth:
        for i in range(5):
            async with auth.from_ip(f"203.0.113.{i + 1}") as somebody:
                await somebody.start(EMAIL)
        assert len(auth.outbox) == 3


async def test_someone_elses_request_does_not_cancel_my_email(auth: AuthHarness) -> None:
    await auth.start(EMAIL)
    mine = auth.token_for(EMAIL)
    async with auth.from_ip("203.0.113.9") as attacker:
        await attacker.start(EMAIL)
    assert (await auth.post("/api/auth/sign-in/link", {"token": mine})).status_code == 200


async def test_sign_in_requests_per_ip_are_limited(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url, monkeypatch, PATHCREATORS_AUTH_START_LIMIT_PER_IP="3"
    ) as auth:
        await auth.refresh_csrf()
        statuses = [(await auth.start(f"p{i}@example.org")).status_code for i in range(4)]
        assert statuses == [202, 202, 202, 429]
        assert len(auth.outbox) == 3


async def test_code_attempts_per_ip_are_limited(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url, monkeypatch, PATHCREATORS_AUTH_VERIFY_LIMIT_PER_IP="3"
    ) as auth:
        await auth.refresh_csrf()
        codes = []
        for i in range(4):
            r = await auth.post(
                "/api/auth/sign-in/code", {"email": f"x{i}@example.org", "code": "000000"}
            )
            codes.append(r.status_code)
        assert codes == [400, 400, 400, 429]


async def test_a_bad_address_gets_a_helpful_answer(auth: AuthHarness) -> None:
    response = await auth.start("not-an-email")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_email"
    assert auth.outbox == []


# --- sessions, cookies, CSRF ------------------------------------------------------------


async def test_session_cookie_is_http_only_and_lax(auth: AuthHarness) -> None:
    response = await auth.sign_in(EMAIL)
    cookie = next(c for c in response.headers.get_list("set-cookie") if c.startswith("pc_session="))
    attrs = {a.strip().lower() for a in cookie.split(";")}
    assert "httponly" in attrs
    assert "samesite=lax" in attrs
    assert "path=/" in attrs
    assert "secure" not in attrs  # http://127.0.0.1 in development only
    assert response.json()["csrf_token"] not in cookie


async def test_cookies_are_secure_and_host_only_on_https(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with auth_harness(
        migrated_database_url,
        monkeypatch,
        PATHCREATORS_AUTH_PUBLIC_BASE_URL="https://pathcreators.example.org",
    ) as auth:
        session = await auth.client.get("/api/auth/session")
        csrf_cookie = session.headers["set-cookie"]
        assert csrf_cookie.startswith("__Host-pc_csrf=")
        attrs = {a.strip().lower() for a in csrf_cookie.split(";")}
        assert {"secure", "httponly", "samesite=lax", "path=/"} <= attrs
        assert not any(a.startswith("domain=") for a in attrs)
        auth.csrf = session.json()["csrf_token"]
        # The client only sends Secure cookies over https, so send the anonymous one by hand.
        token_cookie = csrf_cookie.split(";", 1)[0]
        await auth.post("/api/auth/sign-in", {"email": EMAIL}, headers={"Cookie": token_cookie})
        signed_in = await auth.post(
            "/api/auth/sign-in/code",
            {"email": EMAIL, "code": auth.code_for(EMAIL)},
            headers={"Cookie": token_cookie},
        )
        assert signed_in.status_code == 200
        cookie = next(
            c
            for c in signed_in.headers.get_list("set-cookie")
            if c.startswith("__Host-pc_session=")
        )
        attrs = {a.strip().lower() for a in cookie.split(";")}
        assert {"secure", "httponly", "samesite=lax", "path=/"} <= attrs


async def test_sign_in_rotates_the_session(auth: AuthHarness, engine: AsyncEngine) -> None:
    await auth.sign_in(EMAIL)
    first = auth.client.cookies.get("pc_session")
    await auth.sign_in(EMAIL)  # signing in again, with the old cookie still sent
    second = auth.client.cookies.get("pc_session")
    assert first
    assert second
    assert first != second
    assert await _scalar(engine, "SELECT count(*) FROM auth_sessions") == 1

    auth.set_cookie("pc_session", first)
    assert (await auth.client.get("/api/auth/me")).status_code == 401


async def test_a_planted_session_id_is_useless(auth: AuthHarness) -> None:
    auth.set_cookie("pc_session", "attacker-chosen-value")
    await auth.refresh_csrf()  # the stale cookie is dropped
    assert "pc_session" not in auth.client.cookies
    await auth.sign_in(EMAIL)
    assert auth.client.cookies.get("pc_session") != "attacker-chosen-value"


async def test_sign_out_ends_the_server_side_session(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await auth.sign_in(EMAIL)
    token = auth.client.cookies.get("pc_session")
    assert token
    out = await auth.post("/api/auth/sign-out")
    assert out.status_code == 200
    assert out.json()["authenticated"] is False
    assert await _scalar(engine, "SELECT count(*) FROM auth_sessions") == 0
    auth.set_cookie("pc_session", token)  # a copy of the old cookie is now useless
    assert (await auth.client.get("/api/auth/me")).status_code == 401


async def test_idle_sessions_expire(auth: AuthHarness, engine: AsyncEngine) -> None:
    await auth.sign_in(EMAIL)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE auth_sessions SET last_seen_at = now() - interval '8 days'")
        )
    assert (await auth.client.get("/api/auth/me")).status_code == 401
    assert await _scalar(engine, "SELECT count(*) FROM auth_sessions") == 0


async def test_state_changes_need_the_csrf_token(auth: AuthHarness) -> None:
    async def status(url: str, body: dict[str, str], token: str | None) -> int:
        headers = {"X-CSRF-Token": token} if token is not None else {}
        if url.endswith("/me"):
            return (await auth.client.patch(url, json=body, headers=headers)).status_code
        return (await auth.client.post(url, json=body, headers=headers)).status_code

    assert await status("/api/auth/sign-in", {"email": EMAIL}, None) == 403
    assert await status("/api/auth/sign-in", {"email": EMAIL}, "made-up") == 403
    assert auth.outbox == []

    await auth.sign_in(EMAIL)
    good = auth.csrf
    assert await status("/api/auth/me", {"display_name": "Maya"}, None) == 403
    assert await status("/api/auth/me", {"display_name": "Maya"}, good) == 200
    assert await status("/api/auth/sign-out", {}, None) == 403
    cross = await auth.client.post(
        "/api/auth/sign-out", headers={"X-CSRF-Token": good, "Sec-Fetch-Site": "cross-site"}
    )
    assert cross.status_code == 403
    assert (await auth.client.get("/api/auth/me")).status_code == 200  # still signed in


async def test_people_can_change_their_name(auth: AuthHarness) -> None:
    await auth.sign_in(EMAIL)
    r = await auth.client.patch(
        "/api/auth/me", json={"display_name": "  Maya   C. "}, headers={"X-CSRF-Token": auth.csrf}
    )
    assert r.status_code == 200
    assert r.json()["display_name"] == "Maya C."
    blank = await auth.client.patch(
        "/api/auth/me", json={"display_name": "  "}, headers={"X-CSRF-Token": auth.csrf}
    )
    assert blank.status_code == 422
    assert blank.json()["detail"]["code"] == "invalid_name"


async def test_a_disabled_account_cannot_sign_in_or_keep_its_session(
    auth: AuthHarness, engine: AsyncEngine
) -> None:
    await auth.sign_in(EMAIL)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE users SET disabled_at = now()"))
    assert (await auth.client.get("/api/auth/me")).status_code == 401
    await auth.refresh_csrf()
    await auth.start(EMAIL)
    r = await auth.post("/api/auth/sign-in/code", {"email": EMAIL, "code": auth.code_for(EMAIL)})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "account_disabled"


async def test_session_endpoint_is_not_cached(auth: AuthHarness) -> None:
    response = await auth.client.get("/api/auth/session")
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["authenticated"] is False
    assert response.json()["dev_login"] is False
