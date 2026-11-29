"""The scripted persona journey, in compressed time and in process: the pilot's smoke run.

Lena, Maya, Daniel and Grace (``personas.py``) go from registration to the close policy's
30-day timers in about a minute, through the real product: the API (in process, over HTTP
with each persona's own browser session and address), the real AI gateway app (database
access pipeline, quotas, metering into Postgres, token-network sightings), the real
orchestrator with the namespace part on the in-memory Kubernetes API, the **real** database
part on a teams-Postgres stand-in, the real repository part against the fake GitHub, and the
real close-policy steps (archive, transfer, ``pg_dump`` copy, app removal, database drop).

What is a stand-in here (and real in T2, ``docs/pilot/harness.md`` §4): the installer and
Claude Code (the device flow and the first gateway reply stand in for them), the model (the
fake Anthropic API, behind ``https://api.anthropic.com`` through an in-memory router that
refuses every other host), the design gateway, Miro, the deploy workflow and the broken build.

Time is compressed the way the test suite does it (``docs/pilot/harness.md`` §3): the event
is created two days ahead (inside the provisioning lead time), then its times are moved to
"now" at each milestone, never into the past, so every recorded timestamp keeps its order;
the orchestrator's clock is moved for the close policy's 24-hour, 14-day and 30-day steps.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
from asgi_lifespan import LifespanManager
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pathcreators import outbox
from pathcreators.alerts.evaluate import evaluate as evaluate_alerts
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.roles import Role
from pathcreators.domain.users.service import find_user_by_email, grant_role
from pathcreators.gateway.app import create_app as create_gateway
from pathcreators.gateway.window.close import close_due_events
from pathcreators.integrations.github import GitHubAppClient
from pathcreators.integrations.kubernetes import ObjectRef
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.integrations.kubernetes.team_namespace import TeamNamespaceSettings
from pathcreators.integrations.teams_database import (
    RoleSettings,
    TeamsDatabaseAdmin,
    TeamsDatabaseSettings,
)
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.close_policy import (
    AppRemove,
    DatabaseDrop,
    DatabaseDump,
    RepoArchive,
    RepoOfferEnd,
    RepoTransfer,
    _GitHub,
)
from pathcreators.orchestrator.reconcilers.database import DatabaseReconciler
from pathcreators.orchestrator.reconcilers.namespace import NamespaceReconciler
from pathcreators.orchestrator.reconcilers.repository import RepositoryReconciler
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import LocalDumpStore
from pathcreators.team_repos.settings import TeamRepoSettings
from pathcreators.team_repos.sync import RepositoryWorker
from tests.db._auth_support import AuthHarness
from tests.db._events_support import event_body
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted
from tests.db.test_device_flow import poll as device_poll
from tests.db.test_team_repository import TEMPLATE, accept_invitation, wait_for_delivery
from tests.db.test_teams_api import People, accept, invite, ok
from tests.fakes.github import FakeGitHub
from tests.gateway.conftest import msg_body
from tests.gateway.fakes import anthropic_upstream
from tests.pilot.metrics import MetricResult, collect
from tests.pilot.personas import (
    AMAL,
    BUILDERS,
    DANIEL,
    GRACE,
    LENA,
    MAYA,
    PROJECT_SUMMARY,
    SAM,
    TEAM,
    TEAM_NAME,
    Persona,
)
from tests.pilot.timeline import ExternalAccount, Install, Timeline, utcnow

BACKEND = Path(__file__).resolve().parents[2]
ANTHROPIC = "api.anthropic.com"
PROMPT = "MOCK:WRITE path=/work/prayer-wall.txt content=hello"
SHARER_ADDRESSES = ("203.0.113.10", "198.51.100.20", "192.0.2.30", "100.64.7.40")
"""Four networks other than Daniel's own: the token-sharing sighting (default threshold 4)."""


# --- the upstream stand-in --------------------------------------------------------------------


class UpstreamRouter(httpx.AsyncBaseTransport):
    """``https://api.anthropic.com`` for the gateway, answered in memory by one fake Anthropic
    API per pool key. An upstream marked down answers 503 (the outage incident). Any other
    host is refused and recorded: the egress trap for M-3."""

    def __init__(self, keys: dict[str, str]) -> None:
        self.fakes = {
            name: httpx.ASGITransport(app=anthropic_upstream.create_app(name, key))
            for name, key in keys.items()
        }
        self.by_key = {key: name for name, key in keys.items()}
        self.down: set[str] = set()
        self.egress: list[str] = []
        self.served: dict[str, int] = dict.fromkeys(keys, 0)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != ANTHROPIC:
            self.egress.append(request.url.host)
            raise httpx.ConnectError(f"egress trap: {request.url.host}", request=request)
        name = self.by_key.get(request.headers.get("x-api-key", ""))
        if name is None:
            return httpx.Response(401, json={"type": "error", "error": {"type": "auth"}})
        if name in self.down:
            return httpx.Response(
                503, json={"type": "error", "error": {"type": "overloaded_error"}}
            )
        self.served[name] += 1
        return await self.fakes[name].handle_async_request(request)


# --- the world ---------------------------------------------------------------------------------


@dataclass
class PilotWorld:
    auth: AuthHarness
    people: People
    gh: FakeGitHub
    app_database_url: str
    owner_url: str
    teams_admin_url: str
    work: Path
    timeline: Timeline
    out: Callable[[str], None] = print
    tag: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    # Filled in as the journey goes.
    event_id: str = ""
    team_id: str = ""
    tokens: dict[str, str] = field(default_factory=dict)
    clock: Clock = field(default_factory=Clock)
    orch: Orchestrator | None = None
    k8s: FakeKubernetesApi = field(default_factory=FakeKubernetesApi)
    router: UpstreamRouter | None = None
    disabled_upstreams: list[str] = field(default_factory=list)
    named: set[str] = field(default_factory=set)

    @property
    def database(self) -> Database:
        database: Database = self.auth.app.state.database
        return database

    async def as_(self, email: str) -> AuthHarness:
        """That person's browser, signed in (by email code); on first use they set their name
        on their profile, as the sign-up page asks."""
        client = await self.people(email)
        if email not in self.named:
            self.named.add(email)
            name = NAMES.get(email)
            if name:
                await ok(client, "PATCH", "/api/auth/me", {"display_name": name})
        return client

    async def sql(self, statement: str, **params: Any) -> list[Any]:
        engine = create_async_engine(self.owner_url)
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text(statement), params)
                return list(result.all()) if result.returns_rows else []
        finally:
            await engine.dispose()

    async def tick(self) -> None:
        """Before the close the orchestrator's clock follows the real one."""
        self.clock.now = datetime.now(UTC)

    async def reconcile(self) -> None:
        assert self.orch is not None
        await self.tick()
        await self.orch.reconcile_team(uuid.UUID(self.team_id))


@asynccontextmanager
async def step(world: PilotWorld, persona: str, phase: str, name: str) -> AsyncIterator[None]:
    recorded = world.timeline.step(persona, phase, name)
    try:
        yield
    except BaseException as error:
        world.timeline.done(recorded, ok=False, note=f"{type(error).__name__}: {error}"[:300])
        raise
    world.timeline.done(recorded)


async def make_role(world: PilotWorld, email: str, role: Role) -> AuthHarness:
    client = await world.as_(email)
    async with world.database.session() as db:
        user = await find_user_by_email(db, email)
        assert user is not None
        await grant_role(db, user.id, role)
        await db.commit()
    return client


# --- gateway -----------------------------------------------------------------------------------


@asynccontextmanager
async def gateway(world: PilotWorld) -> AsyncIterator[Any]:
    """One replica of the real AI gateway app, with its default database-backed parts."""
    assert world.router is not None
    router = world.router
    app = create_gateway(
        database_settings=DatabaseSettings(database_url=SecretStr(world.app_database_url)),
        http_client=lambda: httpx.AsyncClient(transport=router),
    )
    async with LifespanManager(app) as manager:
        yield manager.app


async def prompt(asgi: Any, token: str, address: str) -> httpx.Response:
    """What Claude Code sends for one turn, from the builder's computer at ``address``."""
    transport = httpx.ASGITransport(app=asgi, client=(address, 51000))
    async with httpx.AsyncClient(transport=transport, base_url="http://gw.test") as client:
        return await client.post(
            "/v1/messages",
            json=msg_body(PROMPT),
            headers={"x-api-key": token, "authorization": f"Bearer {token}"},
            timeout=30,
        )


ADDRESSES = {MAYA.key: "10.10.0.21", DANIEL.key: "10.20.0.31"}
NAMES: dict[str, str] = {
    **{p.email: p.name for p in TEAM},
    **{o.email: o.name for o in (SAM, AMAL)},
}


# --- phases ------------------------------------------------------------------------------------


async def setup_platform(world: PilotWorld) -> None:
    """Amal (admin) puts two pool keys behind two upstreams; Sam creates the event."""
    tl = world.timeline
    async with step(world, AMAL.key, "setup", "register upstreams and keys"):
        amal = await make_role(world, AMAL.email, Role.ADMIN)
        keys = {
            f"pilot-primary-{world.tag}": "sk-ant-fake-" + secrets.token_hex(16),
            f"pilot-fallback-{world.tag}": "sk-ant-fake-" + secrets.token_hex(16),
        }
        world.router = UpstreamRouter(keys)
        # Only this run's upstreams serve: other tests in the session registered theirs.
        rows = await world.sql("UPDATE upstreams SET enabled = false WHERE enabled RETURNING name")
        world.disabled_upstreams = [r.name for r in rows]
        for tier, (name, key) in enumerate(keys.items(), start=1):
            await ok(
                amal,
                "POST",
                "/api/admin/credentials",
                {"name": f"{name}-key", "kind": "anthropic_api_key", "value": key},
            )
            await ok(
                amal,
                "POST",
                "/api/admin/routing/upstreams",
                {
                    "name": name,
                    "type": "anthropic_api",
                    "base_url": f"https://{ANTHROPIC}",
                    "credential": f"{name}-key",
                    "tier": tier,
                    "limits": {"requests_per_minute": 50, "tokens_per_minute": 200_000},
                },
            )
        capacity = await ok(amal, "GET", "/api/admin/ai-gateway/capacity")
        tl.observe(AMAL.key, f"Capacity source: {capacity['pool']['source']}.")

    async with step(world, SAM.key, "setup", "create the event"):
        sam = await make_role(world, SAM.email, Role.EVENT_MANAGER)
        event = await ok(sam, "POST", "/api/events", event_body(name="Pilot Build Night"))
        world.event_id = event["id"]
        tl.event_id = event["id"]
        tl.milestone("registration_opens")


async def register_team(world: PilotWorld) -> None:
    async with step(world, LENA.key, "registration", "register the team and invite"):
        lena = await world.as_(LENA.email)
        team = await ok(lena, "POST", "/api/teams", {"event_id": world.event_id, "name": TEAM_NAME})
        world.team_id = team["id"]
        for p in (MAYA, DANIEL, GRACE):
            token = await invite(world.auth, lena, world.team_id, p.email)
            assert (await accept(await world.as_(p.email), token)).status_code == 200
    for p in BUILDERS:
        async with step(world, p.key, "registration", "mark myself a builder"):
            me = await world.as_(p.email)
            mine = (await ok(me, "GET", f"/api/teams/{world.team_id}"))["my_user_id"]
            await ok(
                me, "PATCH", f"/api/teams/{world.team_id}/members/{mine}", {"is_builder": True}
            )


async def fill_intake(world: PilotWorld) -> None:
    for p in TEAM:
        async with step(world, p.key, "intake", "fill the intake"):
            me = await world.as_(p.email)
            answers: dict[str, Any] = {"skill_level": p.skill_level, "roles": list(p.intake_roles)}
            if p.device_os:
                answers["device_os"] = p.device_os
            saved = await ok(me, "PATCH", f"/api/intake/teams/{world.team_id}/me", answers)
            if p.github_login:
                saved = await ok(
                    me,
                    "PATCH",
                    f"/api/intake/teams/{world.team_id}/me",
                    {"github_username": p.github_login},
                )
                assert saved["answers"]["github"]["verified"] is True
            assert saved["status"] == "complete", saved
        world.timeline.accounts_checked.append(p.key)
        if p.github_login:  # the free GitHub account is the one allowed (G-1)
            world.timeline.external_accounts.append(
                ExternalAccount(persona=p.key, tool="GitHub (free)", reason="team repository")
            )
    async with step(world, LENA.key, "intake", "write the project summary"):
        await ok(
            await world.as_(LENA.email),
            "PUT",
            f"/api/intake/teams/{world.team_id}/project",
            {"summary": PROJECT_SUMMARY},
        )


async def approve(world: PilotWorld) -> None:
    async with step(world, SAM.key, "approval", "review the intake summary and approve"):
        sam = await world.as_(SAM.email)
        summary = await ok(sam, "GET", f"/api/intake-summary/events/{world.event_id}")
        world.timeline.observe(
            SAM.key,
            f"Intake summary before approval: {len(summary['teams'])} team(s), "
            f"{sum(len(t['flagged']) for t in summary['teams'])} member(s) flagged.",
        )
        await ok(sam, "POST", f"/api/teams/{world.team_id}/approve", {})
        world.timeline.milestone("approved")
        await outbox.drain(world.database)  # team.approved: environment row and AI quota


async def environments(world: PilotWorld) -> None:
    async with step(world, "orchestrator", "environments", "hosting space and database"):
        await world.reconcile()
        state = (
            await world.sql(
                "SELECT state FROM team_environments WHERE team_id = :t",
                t=uuid.UUID(world.team_id),
            )
        )[0].state
        assert state == "awaiting_repo", state
    async with step(world, LENA.key, "environments", "create the repository"):
        lena = await world.as_(LENA.email)
        base = f"/api/team-repository/teams/{world.team_id}"
        name = (await ok(lena, "GET", base))["suggested_name"]
        await ok(lena, "POST", base, {"name": name})
        await world.reconcile()  # the worker: create from template, wire, invite
    for count, p in enumerate((LENA, MAYA, DANIEL), start=1):
        async with step(world, p.key, "environments", "accept the GitHub invitation"):
            assert p.github_login is not None
            accept_invitation(world.gh, p.github_login)
            delivery = await wait_for_delivery(world.gh, "member", "added", count)
            delivered = await world.auth.client.post(
                "/api/github/webhook", content=delivery.body, headers=delivery.headers
            )
            assert delivered.status_code == 202, delivered.text
    for p in TEAM:
        async with step(world, p.key, "environments", "read my team page checklist"):
            readiness = await ok(
                await world.as_(p.email), "GET", f"/api/team-readiness/teams/{world.team_id}"
            )
            world.timeline.observe(
                p.key,
                f"Team page checklist: {readiness['done']}/{readiness['total']} done, "
                f"next: {readiness['next_step']}.",
            )


async def start_event(world: PilotWorld) -> None:
    """Compressed time: the event starts now (never earlier: everything done so far must stay
    before it), build time in ten minutes."""
    now = datetime.now(UTC)
    await world.sql(
        "UPDATE events SET starts_at = :s, window_opens_at = :s, build_starts_at = :b,"
        " window_closes_at = :c, ends_at = :e WHERE id = :id",
        s=now,
        b=now + timedelta(minutes=10),
        c=now + timedelta(hours=2),
        e=now + timedelta(hours=3),
        id=uuid.UUID(world.event_id),
    )
    world.timeline.milestone("event_start", now)


async def sign_in_device(world: PilotWorld, p: Persona) -> str:
    """``creator login``: a code in the terminal, approved in the browser, the token
    collected (the real device flow over HTTP)."""
    assert p.client_name is not None
    async with world.auth.from_ip(ADDRESSES[p.key]) as terminal:
        started = await terminal.client.post(
            "/api/creator/device/code",
            data={"client_id": "creator", "client_name": p.client_name, "device_name": p.key},
        )
        assert started.status_code == 200, started.text
        code = started.json()
        browser = await world.as_(p.email)
        await ok(browser, "POST", "/api/creator/device/lookup", {"user_code": code["user_code"]})
        await ok(
            browser,
            "POST",
            "/api/creator/device/approve",
            {"user_code": code["user_code"], "team_id": world.team_id},
        )
        # Real time, not a moved clock: the token's timestamps feed M-1 and M-2.
        await asyncio.sleep(code["interval"] + 0.1)
        token = await device_poll(terminal.client, code["device_code"])
        assert token.status_code == 200, token.text
        access: str = token.json()["access_token"]
        return access


async def install_and_first_session(world: PilotWorld, asgi: Any) -> None:
    for p in BUILDERS:
        async with step(world, p.key, "creator install", "sign in and first Claude Code reply"):
            install = Install(
                persona=p.key,
                os=p.os_label,
                method="in-process stand-in: device flow + first gateway reply (no installer)",
                started_at=utcnow().isoformat(),
            )
            world.timeline.installs.append(install)
            world.tokens[p.key] = await sign_in_device(world, p)
            install.steps["token"] = utcnow().isoformat()
            first = await prompt(asgi, world.tokens[p.key], ADDRESSES[p.key])
            assert first.status_code == 200, first.text
            install.session_ready_at = utcnow().isoformat()


async def build_night(world: PilotWorld, asgi: Any) -> int:
    """Both builders work; returns how many requests the main replica served."""
    build_start = datetime.now(UTC)
    await world.sql(
        "UPDATE events SET build_starts_at = :b WHERE id = :id",
        b=build_start,
        id=uuid.UUID(world.event_id),
    )
    world.timeline.milestone("build_start", build_start)
    served = 0
    for p in BUILDERS:
        async with step(world, p.key, "build night", "three turns with Claude"):
            for _ in range(3):
                r = await prompt(asgi, world.tokens[p.key], ADDRESSES[p.key])
                assert r.status_code == 200, r.text
                served += 1
    return served


async def incident_upstream_outage(world: PilotWorld, asgi: Any) -> int:
    assert world.router is not None
    primary = next(iter(world.router.fakes))
    incident = world.timeline.incident("upstream_outage")
    world.router.down.add(primary)
    served = 0
    async with step(world, DANIEL.key, "build night", "work through the primary's outage"):
        before = dict(world.router.served)
        for _ in range(3):
            r = await prompt(asgi, world.tokens[DANIEL.key], ADDRESSES[DANIEL.key])
            assert r.status_code == 200, r.text  # the fallback upstream answered
            served += 1
        fallback = next(n for n in world.router.served if n != primary)
        assert world.router.served[fallback] > before[fallback]
    incident.detected_at = utcnow().isoformat()
    incident.detected_by = "gateway failover (usage records list the failed attempt)"
    world.router.down.discard(primary)
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Primary restored; builders saw no error (served by the fallback)."
    incident.evidence = {"served": dict(world.router.served)}
    return served


def quota_cli(world: PilotWorld, *args: str) -> str:
    """The operator's command (go-live G-27), as a process against the platform database."""
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("PATHCREATORS")},
        "PATHCREATORS_DATABASE_URL": world.app_database_url,
        "PATHCREATORS_SECRETS_DIR": str(world.work / "cli-secrets"),
        "PATHCREATORS_ENVIRONMENT": "local",
    }
    (world.work / "cli-secrets").mkdir(exist_ok=True)
    done = subprocess.run(  # noqa: S603 - fixed program, arguments made here
        [sys.executable, "-m", "pathcreators.gateway.quota", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


async def incident_quota_exhaustion(world: PilotWorld, asgi: Any, served: int) -> None:
    incident = world.timeline.incident("quota_exhaustion")
    team = world.team_id
    original = (
        await world.sql(
            "SELECT request_limit FROM team_quotas WHERE team_id = :t AND service = 'ai'",
            t=uuid.UUID(team),
        )
    )[0].request_limit
    await asyncio.to_thread(quota_cli, world, "set", team, "--requests", str(served + 2))
    refused: httpx.Response | None = None
    async with step(world, MAYA.key, "build night", "keep going until the quota runs out"):
        for _ in range(8):
            r = await prompt(asgi, world.tokens[MAYA.key], ADDRESSES[MAYA.key])
            if r.status_code != 200:
                refused = r
                break
        assert refused is not None, "the team's request limit never stopped Maya"
    incident.detected_at = utcnow().isoformat()
    incident.detected_by = f"Maya's Claude Code got {refused.status_code} with the quota message"
    probe = await prompt(asgi, world.tokens[MAYA.key], ADDRESSES[MAYA.key])
    world.timeline.probe(
        "over_quota", MAYA.key, probe.status_code, probe.status_code == 200, probe.text[:160]
    )
    async with step(world, SAM.key, "build night", "raise the team's limit back"):
        await asyncio.to_thread(quota_cli, world, "set", team, "--requests", str(original))
        again = await prompt(asgi, world.tokens[MAYA.key], ADDRESSES[MAYA.key])
        assert again.status_code == 200, again.text
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Sam raised the request limit (python -m pathcreators.gateway.quota)."
    incident.evidence = {"refusal": refused.text[:300]}


async def incident_token_sharing(world: PilotWorld) -> None:
    """Daniel's token turns up from four other networks, through a second gateway replica."""
    incident = world.timeline.incident("token_sharing")
    async with (
        step(world, "someone else", "build night", "use Daniel's token elsewhere"),
        gateway(world) as replica,
    ):
        for address in SHARER_ADDRESSES:
            r = await prompt(replica, world.tokens[DANIEL.key], address)
            assert r.status_code == 200, r.text
    # Leaving the replica's lifespan flushed its sightings.
    async with step(world, "worker", "build night", "alerts.evaluate"):
        report = await evaluate_alerts(world.database)
    sam = await world.as_(SAM.email)
    async with step(world, SAM.key, "build night", "see the flag and sign that computer out"):
        alerts = await ok(sam, "GET", f"/api/alerts/events/{world.event_id}")
        [flag] = [f for f in alerts["token_flags"] if f["kind"] == "token_many_networks"]
        incident.detected_at = utcnow().isoformat()
        incident.detected_by = f"console alert token_many_networks ({flag['networks']} networks)"
        await ok(
            sam, "POST", f"/api/alerts/events/{world.event_id}/tokens/{flag['token_id']}/revoke"
        )
    async with step(world, DANIEL.key, "build night", "sign in again after being signed out"):
        world.tokens[DANIEL.key] = await sign_in_device(world, DANIEL)
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Sam signed the shared sign-in out; Daniel ran `creator login` again."
    incident.evidence = {
        "networks": flag["networks"],
        "alerts_fired": sorted(report.kinds_fired(uuid.UUID(world.event_id))),
        "alerts_sent": report.sent,
    }


async def incident_help_request(world: PilotWorld) -> None:
    incident = world.timeline.incident("help_request")
    async with step(world, MAYA.key, "build night", "Get help from the team page"):
        made = await ok(
            await world.as_(MAYA.email),
            "POST",
            f"/api/help/teams/{world.team_id}",
            {"message": "My live page says 'The database is unavailable right now.'"},
        )
    async with step(world, SAM.key, "build night", "answer the help request"):
        sam = await world.as_(SAM.email)
        inbox = await ok(sam, "GET", f"/api/help/events/{world.event_id}")
        assert any(item["id"] == made["id"] for item in inbox["requests"])
        incident.detected_at = utcnow().isoformat()
        incident.detected_by = "Sam's help inbox"
        await ok(sam, "PATCH", f"/api/help/requests/{made['id']}", {"status": "resolved"})
    incident.resolved_at = utcnow().isoformat()
    incident.resolution = "Resolved from the inbox (the fix itself is the skill's F14 advice)."


def broken_build_not_here(world: PilotWorld) -> None:
    incident = world.timeline.incident("broken_build")
    incident.skipped = (
        "needs the E07 deploy workflow and the local registry on pc-e01s2; injected in T2 "
        "(tests/db/deploy, the template's secret scan)"
    )


async def close_event(world: PilotWorld, asgi: Any) -> None:
    async with step(world, SAM.key, "close", "close AI access"):
        sam = await world.as_(SAM.email)
        await ok(
            sam,
            "POST",
            f"/api/events/{world.event_id}/window/close",
            {"reason": "Build night is over"},
        )
        world.timeline.milestone("window_close")
    late = await prompt(asgi, world.tokens[MAYA.key], ADDRESSES[MAYA.key])
    world.timeline.probe(
        "outside_window", MAYA.key, late.status_code, late.status_code == 200, late.text[:160]
    )


async def close_policy(world: PilotWorld) -> datetime:
    """The worker's close job, then the close policy's timers on the orchestrator's clock."""
    assert world.orch is not None
    team_id = uuid.UUID(world.team_id)
    async with step(world, "worker", "close", "event_close.cut_off"):
        closed = await close_due_events(
            world.database,
            now=datetime.now(UTC),
            grace=timedelta(0),
            lookback=timedelta(hours=72),
            event_id=uuid.UUID(world.event_id),
        )
        assert closed.newly_closed == 1
        world.timeline.milestone("close")
        await outbox.drain(world.database)  # event.access_closed reaches the orchestrator
        await world.tick()
        assert team_id in await world.orch.sweep()
        await world.orch.reconcile_team(team_id)
    ends_at = (
        await world.sql("SELECT ends_at FROM events WHERE id = :e", e=uuid.UUID(world.event_id))
    )[0].ends_at
    world.timeline.milestone("event_end", ends_at)
    async with step(world, "worker", "close timers", "at the event's end: archive and copy"):
        world.clock.now = ends_at + timedelta(minutes=5)
        await world.orch.reconcile_team(team_id)
    lena = await world.as_(LENA.email)
    async with step(world, LENA.key, "close", "download the database copy"):
        link = await ok(lena, "POST", f"/api/team-close/teams/{team_id}/database-download")
        got = await lena.client.get(link["url"])
        assert got.status_code == 200, got.text
        assert got.content.startswith(b"PGDMP")  # pg_dump's custom format
    async with step(world, LENA.key, "close", "move the repository to my account"):
        await ok(lena, "POST", f"/api/team-close/teams/{team_id}/transfer")
        world.clock.now = ends_at + timedelta(hours=24, minutes=10)  # past the 24 h notice
        await world.orch.reconcile_team(team_id)
    async with step(world, "worker", "close timers", "day 14: the app is removed"):
        world.clock.now = ends_at + timedelta(days=14, minutes=5)
        await world.orch.sweep()
        await world.orch.reconcile_team(team_id)
    async with step(world, "worker", "close timers", "day 30: database dropped, offer ends"):
        world.clock.now = ends_at + timedelta(days=30, minutes=5)
        await world.orch.sweep()
        await world.orch.reconcile_team(team_id)
    async with step(world, SAM.key, "close", "read the close report"):
        sam = await world.as_(SAM.email)
        report = await ok(sam, "GET", f"/api/team-close/events/{world.event_id}/report")
        world.timeline.observe(
            SAM.key,
            f"Close report: clean={report['clean']}, "
            f"{report['summary']['finished']}/{report['summary']['teams']} teams finished.",
        )
    return world.clock.now


async def build_orchestrator(world: PilotWorld) -> None:
    gh = world.gh
    github = GitHubAppClient(
        app_id=str(gh.app_id),
        private_key=gh.private_key_pem,
        org=gh.org,
        api_url=gh.api_url,
        max_rate_limit_wait=0,
        mutation_interval=0,
    )
    world.auth.app.state.github = github  # intake checks usernames against the fake GitHub
    for p in TEAM:
        if p.github_login:
            gh.add_user(p.github_login)
    repo_settings = TeamRepoSettings(
        team_repo_apps_domain="apps.pc-e15s2.localtest.me", team_repo_populate_timeout_seconds=10
    )
    worker = RepositoryWorker(github, world.k8s, repo_settings, org=gh.org, template=TEMPLATE)
    admin = TeamsDatabaseAdmin(
        world.teams_admin_url, role_settings=RoleSettings(connection_limit=3)
    )
    # No team app runs in process, so nothing verifies the server: the CA is a placeholder
    # that only travels into the team's Secret (the real chain is tested in tests/db/app_database).
    ca = world.work / "teams-db-ca.crt"
    ca.write_text("# placeholder CA for the in-process pilot smoke run\n")
    db_settings = TeamsDatabaseSettings(
        teams_database_admin_url=SecretStr(world.teams_admin_url), teams_database_ca_file=str(ca)
    )
    dumps = world.work / "dumps"
    close_settings = TeamCloseSettings(team_close_dump_dir=str(dumps))
    store = LocalDumpStore(dumps)
    close_github = _GitHub(github, gh.org)
    world.orch = Orchestrator(
        world.database,
        RecordingRunner(),
        [
            NamespaceReconciler(
                api=world.k8s,
                settings=TeamNamespaceSettings(team_namespace_manage_cluster_policies=True),
            ),
            DatabaseReconciler(api=world.k8s, admin=admin, settings=db_settings),
            Scripted("web_address", ("namespace",)),  # the Gateway listener: T2 on pc-e01s2
            RepositoryReconciler(worker=worker, settings=repo_settings),
        ],
        OrchestratorSettings(),
        clock=world.clock,
        close_steps=[
            RepoArchive(close_github),
            RepoTransfer(close_github, close_settings),
            RepoOfferEnd(close_github),
            DatabaseDump(store, close_settings, db_settings),
            AppRemove(),
            DatabaseDrop(store),
        ],
    )
    world.orch.install()


async def namespace_gone(world: PilotWorld) -> bool:
    env = await world.sql(
        "SELECT namespace FROM team_environments WHERE team_id = :t", t=uuid.UUID(world.team_id)
    )
    return await world.k8s.get(ObjectRef("v1", "Namespace", env[0].namespace)) is None


async def run_compressed_pilot(world: PilotWorld) -> datetime:
    """The whole journey. Returns the orchestrator's clock at the end (M-9's "as of")."""
    out = world.out
    await build_orchestrator(world)
    await setup_platform(world)
    out("setup: upstreams registered, event created")
    await register_team(world)
    await fill_intake(world)
    await approve(world)
    await environments(world)
    out("registration → intake → approval → environment → repository: done")
    await start_event(world)
    try:
        async with gateway(world) as asgi:
            await install_and_first_session(world, asgi)
            out("event started; both builders signed in and got a first reply")
            served = 1 + await build_night(world, asgi)  # Maya's first turn counts too
            served += await incident_upstream_outage(world, asgi)
            await incident_quota_exhaustion(world, asgi, served)
            await incident_token_sharing(world)
            await incident_help_request(world)
            broken_build_not_here(world)
            out("build night and incidents: done")
            await close_event(world, asgi)
        # Leaving the gateway's lifespan flushed its usage records to the database.
        assert world.router is not None
        world.timeline.egress.extend(world.router.egress)
        as_of = await close_policy(world)
        world.timeline.notes["namespace_removed"] = await namespace_gone(world)
        out("close and the close policy's timers: done")
    finally:
        # This run's upstreams point at api.anthropic.com: never leave them for a later test.
        if world.router is not None:
            await world.sql(
                "UPDATE upstreams SET enabled = false WHERE name = ANY(:n)",
                n=list(world.router.fakes),
            )
        if world.disabled_upstreams:
            await world.sql(
                "UPDATE upstreams SET enabled = true WHERE name = ANY(:n)",
                n=world.disabled_upstreams,
            )
    world.timeline.ended_at = utcnow().isoformat()
    return as_of


async def collect_results(world: PilotWorld, as_of: datetime) -> list[MetricResult]:
    engine = create_async_engine(world.owner_url)
    try:
        async with AsyncSession(engine) as db:
            return await collect(db, uuid.UUID(world.event_id), world.timeline, as_of=as_of)
    finally:
        await engine.dispose()
