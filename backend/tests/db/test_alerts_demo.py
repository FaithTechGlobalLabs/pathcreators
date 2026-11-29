"""The E12.S3 story demo as a test: **a team at 80 % and a token used from 3 IPs; both alerts
arrive**, by email (a real Mailpit) and in the event's chat (a local fake Slack webhook).

1. Sam, the event's manager, sets the chat webhook from the console API (write-only).
2. Daniel's real builder token (device flow) calls the real AI gateway (its own factory, which
   installs token-network sightings through its middleware extension point), from three
   different addresses.
3. The team's AI spend reaches 80 % of its budget.
4. The worker runs ``alerts.evaluate``, which queues ``outbox.dispatch``; the email and chat
   subscribers deliver.
5. Mailpit has both emails for Sam; the webhook got both messages; the console lists the
   misused sign-in, and Sam signs that computer out.

Every port is picked at run time (Mailpit's container ports, the webhook's port 0).
"""

from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack

import httpx2 as httpx
import pytest
from asgi_lifespan import LifespanManager
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.upstreams import StaticUpstreamSource, UpstreamSpec, UpstreamType
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.providers.base import StaticCredentialResolver
from pathcreators.gateway.providers.policy import RoutingPolicy, StaticPolicySource
from pathcreators.jobs.registry import JobContext, install_jobs, load_jobs
from pathcreators.jobs.runner import ProcrastinateRunner
from pathcreators.settings import get_settings
from tests.db._alerts_support import WebhookReceiver, auth, live_team, use_quota, webhook
from tests.db._auth_support import AuthHarness
from tests.db.test_device_flow import Clock, clock
from tests.db.test_intake_summary import _get_json, mailpit, mailpit_messages
from tests.db.test_team_approval import SAM
from tests.db.test_teams_api import People, ok
from tests.gateway.conftest import MemoryUsageSink, msg_body
from tests.gateway.fakes import anthropic_upstream

__all__ = ["auth", "clock", "mailpit", "webhook"]

ADDRESSES = ("203.0.113.10", "198.51.100.20", "192.0.2.30")


@pytest.fixture
async def people(auth: AuthHarness) -> AsyncIterator[People]:
    async with AsyncExitStack() as stack:
        yield People(auth, stack)


async def use_gateway_from(app_database_url: str, token: str, addresses: tuple[str, ...]) -> None:
    """Daniel's Claude Code calls the real gateway from each address."""
    pool_key = "sk-fake-" + secrets.token_hex(12)
    fake = anthropic_upstream.create_app("anthropic-1", pool_key)
    credential_id = uuid.uuid4()
    app = create_gateway(
        upstreams=StaticUpstreamSource(
            [
                UpstreamSpec(
                    name="anthropic-1",
                    type=UpstreamType.ANTHROPIC_API,
                    base_url="http://anthropic.test",
                    credential_id=credential_id,
                )
            ]
        ),
        credentials=StaticCredentialResolver({credential_id: pool_key}),
        policies=StaticPolicySource(RoutingPolicy()),
        usage=MemoryUsageSink(),
        database_settings=DatabaseSettings(database_url=SecretStr(app_database_url)),
        http_client=lambda: httpx.AsyncClient(
            mounts={"http://anthropic.test": httpx.ASGITransport(app=fake)}
        ),
    )
    headers = {"authorization": f"Bearer {token}", "x-api-key": token}
    async with LifespanManager(app) as manager:
        for address in addresses:
            transport = httpx.ASGITransport(app=manager.app, client=(address, 51000))
            async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
                body = msg_body("MOCK:WRITE path=/work/a.txt content=hi")
                response = await client.post("/v1/messages", json=body, headers=headers)
                assert response.status_code == 200, response.text
    # Leaving the lifespan flushed the sightings to the database.
    assert app.state.token_sightings.written == len(addresses)


async def test_demo_team_at_80_percent_and_a_token_from_3_ips_both_alerts_arrive(
    auth: AuthHarness,
    people: People,
    clock: Clock,
    migrated_database_url: str,
    app_database_url: str,
    mailpit: tuple[int, str],
    webhook: WebhookReceiver,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    team = await live_team(auth, people, clock)

    # 1. Sam sets the event's chat webhook (stored sealed; never shown again).
    await ok(
        team.manager, "PUT", f"/api/alerts/events/{team.event_id}/webhook", {"url": webhook.url}
    )

    # 2. Daniel's token is used from three networks; 3. the team is at 80 %.
    await use_gateway_from(app_database_url, team.token, ADDRESSES)
    await use_quota(auth, team.team_id, 80)

    # 4. The worker evaluates, then dispatches through SMTP (Mailpit) and the chat webhook.
    smtp_port, web = mailpit
    monkeypatch.setenv("PATHCREATORS_EMAIL_TRANSPORT", "smtp")
    monkeypatch.setenv("PATHCREATORS_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("PATHCREATORS_SMTP_PORT", str(smtp_port))
    # The story's demo is "a token used from 3 IPs"; the shipped default is 4 networks.
    monkeypatch.setenv("PATHCREATORS_ALERTS_TOKEN_NETWORKS", "3")
    get_settings.cache_clear()
    engine = create_async_engine(migrated_database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE procrastinate.procrastinate_jobs CASCADE"))
    await engine.dispose()
    load_jobs()
    database = Database.from_settings(DatabaseSettings(database_url=SecretStr(app_database_url)))
    assert database is not None
    runner = ProcrastinateRunner.for_database(
        app_database_url, application_name="pytest-alerts-worker", pool_size=3
    )
    install_jobs(runner, JobContext(database, runner))
    try:
        await runner.open()
        await runner.defer("alerts.evaluate", {})
        await runner.run_until_idle()  # evaluates; queues outbox.dispatch
        await runner.run_until_idle()  # the dispatch: email and chat subscribers
    finally:
        await runner.close()
        await database.dispose()

    # 5. Both emails reached Sam ...
    subjects = sorted(m["Subject"] for m in await mailpit_messages(web, SAM))
    assert len(subjects) == 2, subjects
    assert subjects[0].startswith("A sign-in for ")
    assert subjects[0].endswith("from 3 networks")
    assert subjects[1].endswith("has used 80% of its AI budget")
    first = (await mailpit_messages(web, SAM))[0]
    body = await asyncio.to_thread(_get_json, f"{web}/api/v1/message/{first['ID']}")
    assert "/console" in body["Text"]
    for address in ADDRESSES:
        assert address not in body["Text"]
    # ... and both chat messages reached the webhook.
    texts = sorted(b["text"] for b in webhook.bodies)
    assert len(texts) == 2, texts
    assert any("from 3 networks" in t for t in texts)
    assert any("has used 80% of its AI budget" in t for t in texts)

    # The console flags the sign-in; Sam signs that computer out.
    alerts = await ok(team.manager, "GET", f"/api/alerts/events/{team.event_id}")
    [flag] = alerts["token_flags"]
    assert (flag["networks"], flag["active"], flag["signed_out"]) == (3, True, False)
    await ok(
        team.manager,
        "POST",
        f"/api/alerts/events/{team.event_id}/tokens/{team.token_id}/revoke",
    )
    [flag] = (await ok(team.manager, "GET", f"/api/alerts/events/{team.event_id}"))["token_flags"]
    assert flag["signed_out"] is True
