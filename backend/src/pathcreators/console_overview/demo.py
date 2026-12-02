"""A realistic 50-team event for the console overview's performance test and live demo (E12.S1).

``seed_event`` writes, in bulk, an event whose AI window opened an hour ago with ``teams``
teams of ``members`` people each and every related row the overview reads: intakes, team
environments and their parts, repositories and invitations, builder tokens, AI quotas, AI usage
records, deploys and help requests. Problems are planted on purpose, team by team, and
``SeededEvent.planted`` says which "needs attention" reasons each team should show, so a test can
check that every planted problem is flagged and nothing else is.

Only ever adds rows (all under a new event, with ``@example.org`` people); used by
``python -m pathcreators.console_overview seed-demo`` against a local stack and by
``tests/db/test_console_overview.py``.

**Guarded.** ``seed_event`` refuses (``DemoSeedRefusedError``) unless the process runs in the
``local`` or ``test`` environment *and* the session's database host is a loopback address:
a staging or production database can't be seeded by mistake, even with a copied
``database_url`` (``check_demo_allowed``).
"""

from __future__ import annotations

import hashlib
import ipaddress
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import insert
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.console_overview.attention import Attention
from pathcreators.deployments.models import Deployment
from pathcreators.domain.events.models import Event
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.domain.teams.models import Membership, Team
from pathcreators.domain.users.models import User
from pathcreators.gateway.metering.models import AIUsageRecord
from pathcreators.gateway.metering.writer import add_upstream_totals
from pathcreators.gateway.quota.models import TeamQuota
from pathcreators.help.models import HelpRequest
from pathcreators.orchestrator.state.models import TeamEnvironment, TeamEnvironmentPart
from pathcreators.security.device.models import BuilderToken
from pathcreators.settings import Environment, Settings, get_settings
from pathcreators.team_repos.models import TeamRepoCollaborator, TeamRepository

TEAM_WORDS = [
    "Lamplight",
    "Beacon",
    "Harbour",
    "Cedar",
    "Olive",
    "Mustard",
    "Ember",
    "Compass",
    "Lantern",
    "Anchor",
    "Willow",
    "Summit",
    "Meadow",
    "Kestrel",
    "Juniper",
    "Atlas",
    "Marigold",
    "Orchard",
    "Quarry",
    "Riverbend",
    "Saffron",
    "Thistle",
    "Upland",
    "Vineyard",
    "Wayfarer",
    "Yarrow",
    "Zephyr",
    "Bramble",
    "Copper",
    "Driftwood",
]
FIRST_NAMES = [
    "Lena",
    "Maya",
    "Daniel",
    "Bea",
    "Omar",
    "Sara",
    "Karim",
    "Nour",
    "Elias",
    "Rana",
    "Tariq",
    "Yara",
]
PARTS = ("namespace", "database", "repository", "web_address")
SPEND_CAP_USD = 50
USAGE_ROWS_PER_TEAM = 40


DEMO_ENVIRONMENTS = (Environment.LOCAL, Environment.TEST)


class DemoSeedRefusedError(RuntimeError):
    """Seeding was refused: not a local or test environment, or not a loopback database."""


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_demo_allowed(environment: Environment, url: URL) -> None:
    """Raise ``DemoSeedRefusedError`` unless demo data may be written to ``url`` here."""
    if environment not in DEMO_ENVIRONMENTS:
        raise DemoSeedRefusedError(
            f"Refusing to seed demo data in the {environment.value} environment: "
            "only local and test databases may be seeded."
        )
    if not is_loopback_host(url.host):
        raise DemoSeedRefusedError(
            "Refusing to seed demo data: the database isn't on this computer "
            "(its host must be localhost or a loopback address)."
        )


@dataclass
class SeededEvent:
    event_id: uuid.UUID
    team_ids: list[uuid.UUID] = field(default_factory=list)
    planted: dict[uuid.UUID, set[Attention]] = field(default_factory=dict)
    """The reasons each team should show (empty: it shouldn't need attention)."""

    @property
    def needing_attention(self) -> int:
        return sum(1 for reasons in self.planted.values() if reasons)


def _github_id() -> int:
    return secrets.randbelow(2**52) + 10_000_000


class _Rows:
    """Rows per table, inserted in foreign-key order."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}

    def add(self, model: Any, **row: Any) -> dict[str, Any]:
        self.tables.setdefault(model.__tablename__, []).append(row)
        return row

    async def write(self, db: AsyncSession) -> None:
        order: list[Any] = [
            User,
            Team,
            Membership,
            Intake,
            TeamEnvironment,
            TeamEnvironmentPart,
            TeamRepository,
            TeamRepoCollaborator,
            BuilderToken,
            TeamQuota,
            AIUsageRecord,
            Deployment,
            HelpRequest,
        ]
        for model in order:
            # One executemany per set of keys: rows of a table don't all set the same columns.
            groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
            for row in self.tables.get(model.__tablename__, []):
                groups.setdefault(tuple(sorted(row)), []).append(row)
            for group in groups.values():
                await db.execute(insert(model), group)
        # As the gateway's metering writer does: the usage per upstream the routing panel reads
        # is kept as running totals (E14.S6 R-43), never grouped from the records.
        await add_upstream_totals(db, self.tables.get(AIUsageRecord.__tablename__, []))


async def seed_event(
    db: AsyncSession,
    *,
    now: datetime,
    teams: int = 50,
    members: int = 6,
    name: str | None = None,
) -> SeededEvent:
    """Add an event in its build window with ``teams`` teams and planted problems. The caller
    commits. Refuses outside a local or test environment with a loopback database."""
    check_demo_allowed(get_settings(Settings).environment, db.get_bind().engine.url)
    stamp = secrets.token_hex(3)
    starts = now - timedelta(hours=1)
    event = Event(
        name=name or f"Console demo {stamp}",
        timezone="Asia/Beirut",
        starts_at=starts,
        ends_at=starts + timedelta(hours=8),
        build_starts_at=starts + timedelta(minutes=30),
        window_opens_at=starts,
        window_closes_at=starts + timedelta(hours=7),
        max_teams=max(teams, 1),
        max_team_size=max(members, 1),
        quota_ai_tokens=5_000_000,
        quota_ai_requests=5_000,
        quota_design_requests=200,
        spend_cap_usd=SPEND_CAP_USD,
    )
    db.add(event)
    await db.flush()
    seeded = SeededEvent(event_id=event.id)
    rows = _Rows()
    for i in range(teams):
        team_id = uuid.uuid4()
        seeded.team_ids.append(team_id)
        seeded.planted[team_id] = _seed_team(rows, event, team_id, i, members, stamp, now)
    await rows.write(db)
    return seeded


def _status_of(i: int) -> str:
    if i % 25 == 24:
        return "rejected"
    if i % 16 == 15:
        return "pending"
    return "approved"


def _seed_team(
    rows: _Rows,
    event: Event,
    team_id: uuid.UUID,
    i: int,
    size: int,
    stamp: str,
    now: datetime,
) -> set[Attention]:
    planted: set[Attention] = set()
    status = _status_of(i)
    approved = status == "approved"
    users = [uuid.uuid4() for _ in range(size)]
    for j, user_id in enumerate(users):
        first = FIRST_NAMES[(i + j) % len(FIRST_NAMES)]
        rows.add(
            User,
            id=user_id,
            email=f"demo+{stamp}-t{i:02d}-m{j}@example.org",
            display_name=f"{first} {chr(65 + (i * size + j) % 26)}.",
        )
    word = TEAM_WORDS[i % len(TEAM_WORDS)]
    rows.add(
        Team,
        id=team_id,
        event_id=event.id,
        name=f"{word} {i + 1:02d}",
        leader_user_id=users[0],
        status=status,
        decided_at=now - timedelta(days=3) if status != "pending" else None,
        decision_reason="Not enough people yet." if status == "rejected" else None,
    )
    builders = [j < max(1, size - 2) for j in range(size)]
    missing_username = i % 10 == 3
    unverified_username = i % 10 == 7
    github_ids: dict[int, int] = {}
    for j, user_id in enumerate(users):
        membership_id = uuid.uuid4()
        rows.add(
            Membership,
            id=membership_id,
            team_id=team_id,
            event_id=event.id,
            user_id=user_id,
            role="leader" if j == 0 else "member",
            is_builder=builders[j],
            joined_at=now - timedelta(days=10, minutes=j),
        )
        if j == size - 1 and i % 4 == 1:
            continue  # a participant who hasn't started the intake (not a reason on its own)
        intake: dict[str, Any] = {
            "membership_id": membership_id,
            "skill_level": ("never_built", "some_experience", "experienced")[(i + j) % 3],
            "roles": [("design", "front_end", "back_end", "content")[(i + j) % 4]],
            "device_os": ("macos-13-plus", "windows-10-11", "ubuntu-22-plus")[(i + j) % 3],
        }
        if builders[j]:
            if missing_username and j == 1:
                pass
            elif unverified_username and j == 1:
                intake |= {"github_username": f"demo-{stamp}-{i}-{j}", "github_verified": False}
            else:
                gid = _github_id()
                github_ids[j] = gid
                intake |= {
                    "github_username": f"demo-{stamp}-{i}-{j}",
                    "github_user_id": gid,
                    "github_verified": True,
                    "github_checked_at": now - timedelta(days=5),
                }
        rows.add(Intake, **intake)
    if status in ("pending", "approved") and (missing_username or unverified_username):
        planted.add(Attention.USERNAMES_MISSING)
    if status == "pending":
        planted.add(Attention.AWAITING_APPROVAL)

    # Help requests: open, in progress, and some already resolved (not counted).
    for k in range(i % 3):
        rows.add(
            HelpRequest,
            event_id=event.id,
            team_id=team_id,
            raised_by_user_id=users[k],
            source="web",
            message="Our deploy is stuck.",
            team_context={"team": f"{word} {i + 1:02d}"},
            status="resolved",
            resolved_at=now - timedelta(hours=k + 1),
        )
    if i % 9 == 0 or i % 17 == 5:
        rows.add(
            HelpRequest,
            event_id=event.id,
            team_id=team_id,
            raised_by_user_id=users[1],
            source="creator" if i % 2 else "web",
            message="Claude Code says the token expired.",
            team_context={"team": f"{word} {i + 1:02d}"},
            status="open" if i % 9 == 0 else "in_progress",
        )
        planted.add(Attention.HELP_OPEN)

    if not approved:
        return planted

    failed = i % 9 == 4
    awaiting_repo = i % 15 == 2 and not failed
    has_repo = not failed and not awaiting_repo
    env_id = uuid.uuid4()
    short = f"{stamp}-{i:02d}"
    rows.add(
        TeamEnvironment,
        id=env_id,
        team_id=team_id,
        event_id=event.id,
        state="failed" if failed else "awaiting_repo" if awaiting_repo else "active",
        namespace=f"pc-demo-{short}",
        database_name=f"pc_demo_{short.replace('-', '_')}",
        db_secret_ref=f"pc-demo-{short}/database",
        last_error="We couldn't create the team database. We'll try again." if failed else None,
        repo_url=f"https://github.com/faithtech-demo/demo-{short}" if has_repo else None,
        database_size_bytes=(870 if i % 12 == 5 else 40 + i) * 1024 * 1024,
        database_size_state="near_limit" if i % 12 == 5 else "ok",
        database_size_checked_at=now - timedelta(minutes=5),
    )
    if failed:
        planted |= {Attention.PROVISIONING_FAILED, Attention.NO_REPO, Attention.NO_DEPLOY}
    elif awaiting_repo:
        planted |= {Attention.NO_REPO, Attention.NO_DEPLOY}
    if i % 12 == 5:
        planted.add(Attention.DATABASE_NEAR_LIMIT)
    for part in PARTS:
        part_failed = failed and part == "database"
        done = part in ("namespace", "database", "web_address") and not failed
        done = done or (part == "repository" and has_repo) or (failed and part == "namespace")
        rows.add(
            TeamEnvironmentPart,
            environment_id=env_id,
            part=part,
            state="failed" if part_failed else "succeeded" if done else "pending",
            attempts=5 if part_failed else 0,
            last_error="The teams database server refused the connection." if part_failed else None,
            succeeded_at=now - timedelta(days=2) if done else None,
            details={},
        )

    repo_github_id = _github_id()
    if has_repo:
        repo_id = uuid.uuid4()
        repo_problem = i % 13 == 6
        rows.add(
            TeamRepository,
            id=repo_id,
            team_id=team_id,
            event_id=event.id,
            name=f"demo-{short}",
            github_id=repo_github_id,
            full_name=f"faithtech-demo/demo-{short}",
            html_url=f"https://github.com/faithtech-demo/demo-{short}",
            requested_by_user_id=users[0],
            requested_at=now - timedelta(days=2),
            created_on_github_at=now - timedelta(days=2),
            wired_at=now - timedelta(days=2),
            synced_at=now - timedelta(minutes=3),
            last_error="GitHub didn't answer when we updated who can use the repository."
            if repo_problem
            else None,
        )
        if repo_problem:
            planted.add(Attention.REPO_PROBLEM)
        for n, (j, gid) in enumerate(sorted(github_ids.items())):
            collab: dict[str, Any] = {
                "repository_id": repo_id,
                "user_id": users[j],
                "github_user_id": gid,
                "github_login": f"demo-{stamp}-{i}-{j}",
                "status": "accepted",
                "invited_at": now - timedelta(days=2),
                "accepted_at": now - timedelta(days=1),
            }
            if n == 0 and i % 8 == 2:
                collab |= {"status": "pending", "invited_at": now - timedelta(hours=30)}
                collab["accepted_at"] = None
                planted.add(Attention.INVITES_PENDING)
            elif n == 0 and i % 8 == 5:
                collab |= {"status": "pending", "invited_at": now - timedelta(hours=2)}
                collab["accepted_at"] = None
            elif n == 1 and i % 11 == 9:
                collab |= {"status": "failed", "accepted_at": None, "last_error": "Declined."}
                planted.add(Attention.INVITES_FAILED)
            rows.add(TeamRepoCollaborator, **collab)

    # Creator sign-ins: every builder, except one in some teams.
    skip_builder = 2 if i % 7 == 3 else None
    for j, user_id in enumerate(users):
        if not builders[j] or j == skip_builder:
            continue
        for k in range(1 + (i + j) % 2):
            rows.add(
                BuilderToken,
                token_hash=hashlib.sha256(secrets.token_bytes(32)).digest(),
                user_id=user_id,
                team_id=team_id,
                event_id=event.id,
                client_name="Creator 0.9.0 on macOS (arm64)",
                device_name=f"laptop-{k}",
                created_at=now - timedelta(hours=20 + k),
                expires_at=now + timedelta(hours=12),
                revoked_at=now - timedelta(hours=1) if k == 1 else None,
                revoked_reason="signed_out" if k == 1 else None,
            )
    if skip_builder is not None and builders[skip_builder]:
        planted.add(Attention.BUILDERS_NOT_ONBOARDED)

    # The AI quota: one team in ten near its budget.
    budget = SPEND_CAP_USD * MICROS_PER_USD
    share = 0.85 if i % 10 == 8 else 0.1 + (i % 5) / 10
    rows.add(
        TeamQuota,
        team_id=team_id,
        event_id=event.id,
        service="ai",
        unit="usd_micros",
        budget_micros=budget,
        token_limit=event.quota_ai_tokens,
        request_limit=event.quota_ai_requests,
        rate_per_minute=60,
        burst=20,
        max_concurrent=8,
        used_micros=int(budget * share),
        used_tokens=int(event.quota_ai_tokens * share / 2),
        used_requests=int(event.quota_ai_requests * share / 2),
        last_used_at=now - timedelta(minutes=2),
        source="event_defaults",
    )
    if share >= 0.8:
        planted.add(Attention.BUDGET_HIGH)
    for k in range(USAGE_ROWS_PER_TEAM):
        rows.add(
            AIUsageRecord,
            record_id=uuid.uuid4(),
            occurred_at=now - timedelta(minutes=k * 3),
            event_id=event.id,
            team_id=team_id,
            builder_id=users[k % 2],
            token_id=None,
            route="/v1/messages",
            requested_model="claude-sonnet-4-5",
            served_model="claude-sonnet-4-5",
            upstream="anthropic-a",
            status=200,
            outcome="ok",
            stream=True,
            complete=True,
            input_tokens=1200,
            output_tokens=400,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=800,
            cost_micros=9_000,
            price_ref="default",
            request_bytes=4_000,
            response_bytes=2_000,
            duration_ms=2_300,
            attempts=["anthropic-a:ok"],
        )

    # Deploys: a history for most teams; none for some; the latest failed for others.
    if has_repo and i % 6 != 1:
        last_failed = i % 14 == 10
        count = 3 + i % 5
        for k in range(count):
            latest = k == count - 1
            rows.add(
                Deployment,
                team_id=team_id,
                event_id=event.id,
                repository_github_id=repo_github_id,
                commit_sha=secrets.token_hex(20),
                run_id=1_000_000 + i * 100 + k,
                run_attempt=1,
                status="failed" if latest and last_failed else "succeeded",
                started_at=now - timedelta(minutes=(count - k) * 20),
                finished_at=now - timedelta(minutes=(count - k) * 20 - 3),
                log_url=f"https://github.com/faithtech-demo/demo-{short}/actions/runs/{k}",
                actor=f"demo-{stamp}-{i}-0",
            )
        if last_failed:
            planted.add(Attention.DEPLOY_FAILED)
    elif has_repo:
        planted.add(Attention.NO_DEPLOY)
    return planted


async def grant_demo_manager(db: AsyncSession, email: str, event_id: uuid.UUID) -> None:
    """Make an existing account a manager of the seeded event (it must have signed in once)."""
    from pathcreators.domain.users.roles import Role
    from pathcreators.domain.users.service import find_user_by_email, grant_role

    user = await find_user_by_email(db, email)
    if user is None:
        raise LookupError(f"no account for {email}: sign in once on the web first")
    await grant_role(db, user.id, Role.EVENT_MANAGER, event_id=event_id)
