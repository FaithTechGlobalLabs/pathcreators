"""A whole venue signs in from one NAT address (E14.S6 R-14).

Everyone on the venue network reaches PathCreators from one public IP, so the per-IP limits are
only a ceiling against bulk abuse. The limits that stop someone flooding or guessing one
person's sign-in are keyed on the address (and the address plus IP), and they still hold.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator

import pytest

from pathcreators.settings import get_settings
from tests.db._auth_support import AuthHarness, auth_harness

VENUE_IP = "198.51.100.200"
VENUE = 150
"""More builders than the pilot expects, all behind one address."""


@pytest.fixture
async def auth(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    async with auth_harness(migrated_database_url, monkeypatch) as harness:
        yield harness


async def test_a_whole_venue_behind_one_address_can_sign_in(auth: AuthHarness) -> None:
    async with auth.from_ip(VENUE_IP) as venue:
        emails = [f"builder{i}@example.org" for i in range(VENUE)]
        for email in emails:
            assert (await venue.start(email)).status_code == 202
        for email in emails:
            token = venue.token_for(email)
            # The browser previews the link first, then uses it: both count per IP.
            assert (
                await venue.post("/api/auth/sign-in/link/preview", {"token": token})
            ).status_code == 200
            signed_in = await venue.post("/api/auth/sign-in/link", {"token": token})
            assert signed_in.status_code == 200, (email, signed_in.text)


async def test_one_address_is_still_limited_from_the_venue(auth: AuthHarness) -> None:
    """The targeted limits survive the higher per-IP ceiling: flooding one person's inbox from
    the venue sends only ``start_limit_per_email_ip`` emails, and code guesses stop there."""
    config = auth.runtime.config
    async with auth.from_ip(VENUE_IP) as venue:
        for _ in range(config.start_limit_per_email_ip + 5):
            assert (await venue.start("target@example.org")).status_code == 202
        assert len([m for m in auth.outbox if m.to == "target@example.org"]) == (
            config.start_limit_per_email_ip
        )
        reasons = [
            (
                await venue.post(
                    "/api/auth/sign-in/code", {"email": "target@example.org", "code": "000000"}
                )
            ).json()["detail"]["code"]
            for _ in range(config.code_limit_per_email_ip + 1)
        ]
        limit = config.code_limit_per_email_ip
        assert reasons == ["invalid_code"] * limit + ["too_many_attempts"]


async def test_a_whole_venue_signs_creator_in_from_one_address(
    auth: AuthHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The device flow too: every `creator login` starts once and hits the approval page twice
    (look up, approve), all from the venue's one address. 150 builders, a third of them on a
    second computer, stay far below the per-IP ceilings; only per-person limits are tight."""
    monkeypatch.setenv("PATHCREATORS_BUILDER_TOKEN_PEPPER", secrets.token_urlsafe(32))
    # One signed-in browser stands in for every builder's (the per-person limit is not what
    # this test is about; the per-IP buckets are).
    monkeypatch.setenv("PATHCREATORS_DEVICE_VERIFY_LIMIT_PER_USER", "100000")
    get_settings.cache_clear()
    logins = VENUE + VENUE // 3
    async with auth.from_ip(VENUE_IP) as venue:
        await venue.sign_in("builder@example.org")
        for _ in range(logins):
            started = await venue.client.post(
                "/api/creator/device/code", data={"client_id": "creator"}
            )
            assert started.status_code == 200, started.text
            code = started.json()["user_code"]
            looked = await venue.post("/api/creator/device/lookup", {"user_code": code})
            assert looked.status_code != 429, looked.text
            approve = {"user_code": code, "team_id": str(uuid.uuid4())}
            approved = await venue.post("/api/creator/device/approve", approve)
            assert approved.status_code != 429, approved.text
