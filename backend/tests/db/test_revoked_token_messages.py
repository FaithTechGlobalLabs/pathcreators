"""A builder whose computer someone else signed out reads why at once (E15.S2 pilot fix).

The pilot found that after an event manager signed Daniel's shared computer out (the alerts
panel's **Sign out this computer**), his Claude Code showed nothing for minutes: the gateway
answered the revoked token with a 401, and Claude Code retries a 401 (calling its apiKeyHelper
again) about ten times before it gives up. Only a 429 with ``x-should-retry: false`` is shown at
once, so the gateway now explains a token revoked for a reason the builder didn't choose as a
policy denial, the way it already explained the close job's revocations (E13.S1). A token the
builder ended with ``creator logout``, an unknown token and a disabled account's token are
still a plain 401.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pathcreators.gateway.access.pipeline import MESSAGES, DenialKind
from pathcreators.gateway.proxy.errors import GatewayError
from pathcreators.security.device.models import RevokedReason
from pathcreators.security.device.tokens import new_builder_token
from tests.db.test_event_close import (
    _exec,
    add_token,
    app_sessions,
    gateway_pipeline,
    owner,
    pepper,
    refusal,
    seed,
)

__all__ = ["app_sessions", "owner", "pepper"]

pytestmark = pytest.mark.db

EXPLAINED = {
    RevokedReason.ADMIN: "signed_out_by_organiser",
    RevokedReason.REPLACED: "signed_out_replaced",
    RevokedReason.MEMBER_REMOVED: "builder_not_on_team",
    RevokedReason.MEMBER_LEFT: "builder_not_on_team",
    RevokedReason.NO_LONGER_BUILDER: "builder_not_on_team",
    RevokedReason.TEAM_REJECTED: "team_rejected",
    RevokedReason.TEAM_WITHDRAWN: "team_withdrawn",
}


async def test_a_token_someone_else_revoked_is_explained_without_a_retry(
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
    pepper: bytes,
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=2))
    pipeline = gateway_pipeline(app_sessions, pepper)
    for reason, code in EXPLAINED.items():
        token = await add_token(owner, pepper, ids, "maya", revoked=reason.value)
        denied = await refusal(pipeline, token)
        assert (denied.code, denied.kind) == (code, DenialKind.POLICY), reason
        assert denied.message == MESSAGES[code]
        # What Claude Code receives: a 429 it shows at once, never retries.
        response = GatewayError.from_denial(denied).response()
        assert response.status_code == 429
        assert response.headers["x-should-retry"] == "false"
    denied = await refusal(
        pipeline, await add_token(owner, pepper, ids, "maya", revoked=RevokedReason.ADMIN.value)
    )
    assert "an organiser signed this computer out" in denied.message
    assert "`creator login`" in denied.message


async def test_logout_unknown_and_disabled_tokens_stay_a_401(
    owner: async_sessionmaker[AsyncSession],
    app_sessions: async_sessionmaker[AsyncSession],
    pepper: bytes,
) -> None:
    ids = await seed(owner, closes_in=timedelta(hours=2))
    pipeline = gateway_pipeline(app_sessions, pepper)
    logged_out = await add_token(owner, pepper, ids, "maya", revoked=RevokedReason.SIGNED_OUT)
    assert (await refusal(pipeline, logged_out)).code == "bad_token"
    assert (await refusal(pipeline, new_builder_token())).code == "bad_token"
    # A disabled account's token is never explained, whoever revoked it.
    revoked = await add_token(owner, pepper, ids, "lina", revoked=RevokedReason.ADMIN.value)
    await _exec(
        owner, "UPDATE users SET disabled_at = :n WHERE id = :u", n=datetime.now(UTC), u=ids["lina"]
    )
    denied = await refusal(pipeline, revoked)
    assert (denied.code, denied.kind) == ("bad_token", DenialKind.AUTH)
