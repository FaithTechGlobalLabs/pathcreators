"""Seed, report on, or remove the gateway load test's events on local staging (E14.S2).

Runs inside a backend pod, which has the database URL, Redis, the builder-token pepper and
the credential master key as files (never copied out)::

    kubectl -n pathcreators-system exec -i deploy/pathcreators-api -- \\
        python -c "$(cat seed.py)" seed --events 2 --teams 50 --builders 6 \\
        --mock-url 'https://{name}.pc-e14s2-loadtest.svc:8443' <<<"$mock_key"

``seed`` creates ``--events`` events named ``pc-e14s2 gateway load test <n>``, AI window open
now for ``--hours``, each with ``--teams`` approved teams of ``--builders`` builders (D-04
medium: 50 teams of 6, every member a builder). The first event also gets ``--greedy`` teams
the load test drives past their quota, the last one ``--long`` teams whose answers last
minutes (the drain bound). Per team: one builder token per builder (only its HMAC is stored,
as for ``creator login``) and the AI quota at the D-06 defaults (12 concurrent, 120/min).
Shared: two ``anthropic_api`` upstreams pointing at the mocks (one credential, sealed with the
master key) on tier 99; per event, a routing policy using only them. ``seed`` refuses to run
while another event without routing tiers can still send traffic: such an event tries every
enabled upstream, so the mocks would be its last fallback (or its only upstream).

**The orchestrator never provisions these teams.** It gives every approved team without an
environment a namespace and a database. Each seeded team gets, in the same transaction as the
team itself, a placeholder ``team_environments`` row in the terminal ``archived`` state with no
parts: the provisioning sweep skips teams that have an environment, removal skips post-event
states, and every periodic job selects environments by their parts. The placeholders name
namespaces and databases that never exist, and say so in ``last_error``.

It prints one line ``SEED_JSON {…}`` on stdout for the k6 config: team names, kinds, events and
builder tokens (test values made for this run; run.sh keeps them in .run/, git-ignored, and in
a Secret in the load test's namespace).

``report`` prints ``REPORT_JSON {…}``: usage-record outcomes per team kind from the database
and the quota leases still in flight in Redis. No ids, no tokens.

``teardown`` deletes everything ``seed`` made. It is safe to run again, fails loudly (non-zero
exit) when something can't be removed, and, if the orchestrator did provision anything for
these teams (a seed from before the placeholders), rejects the teams so the orchestrator
removes it, waits, and only then deletes the events.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.teams.models import Membership, Team
from pathcreators.domain.upstreams.models import RoutingPolicyRow, Upstream
from pathcreators.domain.users.models import User
from pathcreators.gateway.metering.models import AIUsageRecord as UsageRow
from pathcreators.gateway.providers.routing import bump_routing_version
from pathcreators.gateway.quota.models import AI, USD_MICROS, TeamQuota
from pathcreators.gateway.quota.store import RedisQuotaStore
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from pathcreators.security.credentials import CredentialSettings, CredentialStore
from pathcreators.security.credentials.models import OrgCredential
from pathcreators.security.device.models import BuilderToken
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.security.device.tokens import new_builder_token, token_digest
from pathcreators.settings import Settings, get_settings

PREFIX = "pc-e14s2-loadtest"
EVENT_PREFIX = "pc-e14s2 gateway load test"
UPSTREAMS = ("pc-e14s2-mock-a", "pc-e14s2-mock-b")
CREDENTIAL = "pc-e14s2-mock-key"
ACTOR = audit.Actor.system("pc-e14s2-loadtest")
USD = 1_000_000
MOCK_TIER = 99
"""The mocks' own tier: an event without routing tiers tries every enabled upstream by its own
tier, so they come after any real one. ``seed`` refuses to run while such an event can still
send traffic (its window hasn't closed); the load-test events name the mocks explicitly."""
PLACEHOLDER = "E14.S2 load test placeholder: never provisioned (the orchestrator skips it)"


class SeedError(RuntimeError):
    pass


def log(message: str) -> None:
    sys.stderr.write(message + "\n")


def database() -> Database:
    db = Database.from_settings(get_settings(DatabaseSettings))
    if db is None:
        raise SeedError("database_url is not configured in this pod")
    return db


def redis_url() -> str | None:
    url = get_settings(Settings).redis_url
    return url.get_secret_value() if url else None


def our_events() -> Select[Any]:
    return select(Event.id).where(Event.name.like(f"{EVENT_PREFIX} %"))


def our_teams() -> Select[Any]:
    return select(Team.id).where(Team.event_id.in_(our_events()))


async def events_without_tiers(db: AsyncSession, now: datetime) -> list[str]:
    """Events other than ours, still able to send traffic, whose routing has no tiers."""
    rows = await db.execute(
        select(Event.name, RoutingPolicyRow.tiers)
        .outerjoin(RoutingPolicyRow, RoutingPolicyRow.event_id == Event.id)
        .where(Event.id.not_in(our_events()), Event.window_closes_at > now)
    )
    return sorted(name for name, tiers in rows.all() if not tiers)


async def seed(args: argparse.Namespace) -> None:
    mock_key = sys.stdin.readline().strip()
    if not mock_key:
        raise SeedError("pass the mock's API key on stdin")
    pepper = get_settings(DeviceAuthSettings).pepper()
    if pepper is None:
        raise SeedError("builder_token_pepper is not configured in this pod")
    store = CredentialStore(get_settings(CredentialSettings).keyring())
    db_ = database()
    now = datetime.now(UTC)
    teams_out: list[dict[str, object]] = []
    try:
        async with db_.session() as db:
            if (await db.execute(our_events())).first() is not None:
                raise SeedError("load test events exist already: run teardown first")
            untiered = await events_without_tiers(db, now)
            if untiered:
                raise SeedError(
                    f"{len(untiered)} other event(s) have no routing tiers, so they may fall back "
                    "to every enabled upstream, the mocks included: "
                    + ", ".join(untiered[:5])
                    + ". Give them a routing policy, or run the load test on a cluster without "
                    "them."
                )
            credential = await store.create(
                db,
                name=CREDENTIAL,
                kind="anthropic_api_key",
                value=SecretStr(mock_key),
                description="E14.S2 load test mock upstream (local staging only)",
                actor=ACTOR,
            )
            for name in UPSTREAMS:
                db.add(
                    Upstream(
                        id=uuid.uuid4(),
                        name=name,
                        type="anthropic_api",
                        base_url=args.mock_url.replace("{name}", name),
                        credential_id=credential.id,
                        enabled=True,
                        tier=MOCK_TIER,  # last in any default failover order
                    )
                )
            serial = 0
            for e in range(1, args.events + 1):
                event = Event(
                    id=uuid.uuid4(),
                    name=f"{EVENT_PREFIX} {e}",
                    timezone="UTC",
                    starts_at=now - timedelta(hours=1),
                    ends_at=now + timedelta(hours=args.hours + 1),
                    build_starts_at=now - timedelta(minutes=30),
                    window_opens_at=now - timedelta(minutes=30),
                    window_closes_at=now + timedelta(hours=args.hours),
                    max_teams=args.teams + args.greedy + args.long,
                    max_team_size=max(args.builders, 6),
                    quota_ai_tokens=500_000_000,
                    quota_ai_requests=1_000_000,
                    quota_design_requests=1000,
                    spend_cap_usd=10_000,
                )
                db.add(event)
                db.add(
                    RoutingPolicyRow(
                        id=uuid.uuid4(),
                        event_id=event.id,
                        tiers=[list(UPSTREAMS)],
                        allowed_models=["claude-*"],
                        allowed_types=["anthropic_api"],
                    )
                )
                await db.flush()
                plan = [(f"e{e}-t{i + 1:02d}", "normal") for i in range(args.teams)]
                if e == 1:
                    plan += [(f"e{e}-g{i + 1:02d}", "greedy") for i in range(args.greedy)]
                if e == args.events:
                    plan += [(f"e{e}-l{i + 1:02d}", "long") for i in range(args.long)]
                for name, kind in plan:
                    serial += 1
                    members = [
                        User(
                            id=uuid.uuid4(),
                            email=f"{PREFIX}-{name}-{n}@example.invalid",
                            display_name=f"Load test {name}-{n}",
                        )
                        for n in range(args.builders)
                    ]
                    db.add_all(members)
                    await db.flush()
                    team = Team(
                        id=uuid.uuid4(),
                        event_id=event.id,
                        name=f"{PREFIX} {name}",
                        leader_user_id=members[0].id,
                        status="approved",
                        decided_at=now,
                    )
                    db.add(team)
                    await db.flush()
                    db.add(
                        TeamEnvironment(
                            id=uuid.uuid4(),
                            team_id=team.id,
                            event_id=event.id,
                            state="archived",
                            namespace=f"pc-e14s2-placeholder-{serial:04d}",
                            database_name=f"pc_e14s2_placeholder_{serial:04d}",
                            last_error=PLACEHOLDER,
                        )
                    )
                    tokens = []
                    for n, user in enumerate(members):
                        db.add(
                            Membership(
                                id=uuid.uuid4(),
                                team_id=team.id,
                                event_id=event.id,
                                user_id=user.id,
                                role="leader" if n == 0 else "member",
                                is_builder=True,
                            )
                        )
                        token = new_builder_token()
                        db.add(
                            BuilderToken(
                                id=uuid.uuid4(),
                                token_hash=token_digest(pepper, token),
                                user_id=user.id,
                                team_id=team.id,
                                event_id=event.id,
                                client_name="k6 load test",
                                created_at=now,
                                expires_at=event.window_closes_at + timedelta(hours=1),
                            )
                        )
                        tokens.append(token)
                    db.add(
                        TeamQuota(
                            id=uuid.uuid4(),
                            team_id=team.id,
                            event_id=event.id,
                            service=AI,
                            unit=USD_MICROS,
                            budget_micros=args.budget_usd * USD,
                            token_limit=event.quota_ai_tokens,
                            request_limit=event.quota_ai_requests,
                            rate_per_minute=args.rate_per_minute,
                            burst=args.burst,
                            max_concurrent=args.max_concurrent,
                            source="manual",
                        )
                    )
                    teams_out.append(
                        {"name": name, "event": f"e{e}", "kind": kind, "builders": tokens}
                    )
            # One transaction: the sweep never sees a seeded team without its placeholder.
            await db.commit()
    finally:
        await db_.dispose()
    await bump_routing_version(redis_url())
    sys.stdout.write("SEED_JSON " + json.dumps({"teams": teams_out, "mock_key": mock_key}) + "\n")
    log(f"seeded {args.events} event(s), {len(teams_out)} teams")


async def report() -> None:
    db_ = database()
    out: dict[str, object] = {}
    try:
        async with db_.session() as db:
            rows = (
                await db.execute(select(Team.id, Team.name).where(Team.id.in_(our_teams())))
            ).all()
            kind_of = {tid: name.rsplit(" ", 1)[-1].split("-")[1][0] for tid, name in rows}
            kinds = {"t": "normal", "g": "greedy", "l": "long"}
            outcomes: Counter[str] = Counter()
            for team_id, outcome, n in (
                await db.execute(
                    select(UsageRow.team_id, UsageRow.outcome, func.count())
                    .where(UsageRow.team_id.in_(list(kind_of)))
                    .where(UsageRow.route == "/v1/messages")
                    .group_by(UsageRow.team_id, UsageRow.outcome)
                )
            ).all():
                outcomes[f"{kinds[kind_of[team_id]]}:{outcome}"] += int(n)
            drained_cost = (
                await db.execute(
                    select(func.count(), func.coalesce(func.sum(UsageRow.cost_micros), 0))
                    .where(UsageRow.team_id.in_(list(kind_of)))
                    .where(UsageRow.outcome == "drained")
                )
            ).one()
            out["usage_outcomes"] = dict(sorted(outcomes.items()))
            out["drained_records"] = {
                "count": int(drained_cost[0]),
                "cost_micros": int(drained_cost[1]),
            }
        url = redis_url()
        if url:
            client = Redis.from_url(url)
            try:
                store = RedisQuotaStore(client)
                in_flight: Counter[str] = Counter()
                for team_id, kind in kind_of.items():
                    usage = await store.usage(team_id)
                    if usage is not None:
                        in_flight[kinds[kind]] += usage.in_flight
                out["leases_in_flight"] = dict(in_flight)
            finally:
                await client.aclose()
    finally:
        await db_.dispose()
    sys.stdout.write("REPORT_JSON " + json.dumps(out) + "\n")


async def give_back_environments(db_: Database, wait_seconds: int) -> None:
    """Real environments (not placeholders) for our teams: reject the teams so the
    orchestrator removes them itself, and wait for it."""
    real = (
        select(TeamEnvironment.id)
        .where(TeamEnvironment.team_id.in_(our_teams()))
        .where(
            (TeamEnvironment.last_error.is_distinct_from(PLACEHOLDER))
            | TeamEnvironment.id.in_(select(TeamEnvironmentPart.environment_id))
        )
    )
    async with db_.session() as db:
        found = (await db.execute(real)).all()
        if not found:
            return
        log(f"{len(found)} provisioned environment(s): rejecting the teams so they are removed")
        await db.execute(
            update(Team)
            .where(Team.id.in_(our_teams()), Team.status == "approved")
            .values(
                status="rejected",
                decided_at=datetime.now(UTC),
                decision_reason="E14.S2 load test teardown",
            )
        )
        await db.commit()
    deadline = asyncio.get_running_loop().time() + wait_seconds
    while True:
        async with db_.session() as db:
            left = (await db.execute(real)).all()
        if not left:
            log("the orchestrator removed every provisioned environment")
            return
        if asyncio.get_running_loop().time() > deadline:
            raise SeedError(f"{len(left)} environment(s) still being removed; run teardown again")
        log(f"waiting for the orchestrator: {len(left)} environment(s) left")
        await asyncio.sleep(15)


async def teardown(wait_seconds: int) -> None:
    db_ = database()
    try:
        await give_back_environments(db_, wait_seconds)
        async with db_.session() as db:
            placeholders = await db.execute(
                delete(TeamEnvironment)
                .where(TeamEnvironment.team_id.in_(our_teams()))
                .where(TeamEnvironment.last_error == PLACEHOLDER)
                .returning(TeamEnvironment.id)
            )
            # Cascades to teams, memberships, tokens, quotas, usage records, routing policies.
            events = await db.execute(
                delete(Event).where(Event.id.in_(our_events())).returning(Event.id)
            )
            users = await db.execute(
                delete(User)
                .where(User.email.like(f"{PREFIX}-%@example.invalid"))
                .returning(User.id)
            )
            upstreams = await db.execute(
                delete(Upstream).where(Upstream.name.in_(UPSTREAMS)).returning(Upstream.id)
            )
            await db.execute(delete(OrgCredential).where(OrgCredential.name == CREDENTIAL))
            await db.commit()
            log(
                f"removed {len(events.all())} event(s), {len(placeholders.all())} placeholder(s), "
                f"{len(users.all())} user(s), {len(upstreams.all())} upstream(s)"
            )
            if (await db.execute(our_events())).first() is not None:
                raise SeedError("load test events are still there")
    finally:
        await db_.dispose()
    await bump_routing_version(redis_url())


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("seed")
    s.add_argument("--events", type=int, default=2)
    s.add_argument("--teams", type=int, default=50, help="normal teams per event")
    s.add_argument("--builders", type=int, default=6, help="builders per team")
    s.add_argument("--greedy", type=int, default=2, help="teams past their quota (event 1)")
    s.add_argument(
        "--long", type=int, default=2, help="teams with minutes-long answers (last event)"
    )
    s.add_argument("--hours", type=int, default=3)
    s.add_argument("--mock-url", required=True, help="base URL; {name} = upstream name")
    s.add_argument("--budget-usd", type=int, default=500)
    s.add_argument("--rate-per-minute", type=int, default=120)
    s.add_argument("--burst", type=int, default=60)
    s.add_argument("--max-concurrent", type=int, default=12)
    sub.add_parser("report")
    t = sub.add_parser("teardown")
    t.add_argument("--wait-seconds", type=int, default=900)
    args = parser.parse_args()
    if args.command == "seed":
        asyncio.run(seed(args))
    elif args.command == "report":
        asyncio.run(report())
    else:
        asyncio.run(teardown(args.wait_seconds))


if __name__ == "__main__":
    main()
