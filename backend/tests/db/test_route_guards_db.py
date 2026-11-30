"""The API routes that check their own credential refuse a request without one (E14.S6 R-55).

``tests/route_guards.py`` can't see a check made inside a handler, so each ``IN_HANDLER``
entry of its allowlist is called here, against the real app and database, with no credential
and with a forged one. Each request carries a well-formed body, so the refusal comes from the
credential check, not from body validation.
"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.db._auth_support import AuthHarness, auth_harness
from tests.route_guards import API_ALLOWLIST, Kind

pytestmark = pytest.mark.db

FORGED = "pcb_" + "forged" * 8
REFUSED = {401, 403, 404}

# A well-formed body for each handler-checked route that reads one.
BODIES: dict[tuple[str, str], Any] = {
    ("POST", "/api/auth/dev-login"): {"email": "someone@example.org"},
    ("POST", "/api/creator/logout"): None,
    ("POST", "/api/help/creator"): {"message": "help"},
    ("POST", "/api/deployments/report"): {"status": "succeeded"},
    ("POST", "/api/github/webhook"): {"zen": "hello"},
    ("POST", "/api/observability/debug/error"): None,
}
CHECKED = sorted(key for key, entry in API_ALLOWLIST.items() if entry.kind is Kind.IN_HANDLER)


def test_every_handler_checked_route_is_exercised() -> None:
    unsafe = {key for key in CHECKED if key[0] != "GET"}
    assert unsafe == set(BODIES)


@pytest.fixture
async def harness(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AuthHarness]:
    # Secrets generated per run. With them set, a forged credential goes through the real
    # check (token lookup, HMAC), instead of being refused for "not configured".
    async with auth_harness(
        migrated_database_url,
        monkeypatch,
        PATHCREATORS_BUILDER_TOKEN_PEPPER=secrets.token_urlsafe(32),
        PATHCREATORS_GITHUB_WEBHOOK_SECRET=secrets.token_urlsafe(32),
    ) as h:
        await h.refresh_csrf()
        yield h


@pytest.mark.parametrize(("method", "path"), CHECKED)
async def test_handler_checked_routes_refuse_without_a_credential(
    harness: AuthHarness, method: str, path: str
) -> None:
    body = BODIES.get((method, path))
    attempts: list[dict[str, str]] = [
        {},
        {"authorization": f"Bearer {FORGED}"},
        {"x-hub-signature-256": "sha256=" + "0" * 64, "x-github-event": "ping"},
    ]
    for headers in attempts:
        # The CSRF token is sent too, so a route can't pass for refusing on CSRF alone.
        sent = {"X-CSRF-Token": harness.csrf, **headers}
        response = await harness.client.request(method, path, json=body, headers=sent)
        assert response.status_code in REFUSED, (method, path, headers, response.text[:200])
