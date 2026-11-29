"""Seed and move a team through its stages for the readiness demo (E11.S1).

Run from ``backend/`` against the local stack's database (``.secrets/database_url``):

    uv run --frozen python ../frontend/e2e/readiness-demo/seed.py setup <run>
    uv run --frozen python ../frontend/e2e/readiness-demo/seed.py approve <team_id>
    uv run --frozen python ../frontend/e2e/readiness-demo/seed.py repo <team_id>
    uv run --frozen python ../frontend/e2e/readiness-demo/seed.py accept <team_id>
    uv run --frozen python ../frontend/e2e/readiness-demo/seed.py deploy <team_id> <status> <run>

``setup`` makes an event that starts in two days, three people (Lina leads and has done her
intake, Daniel builds, Maya takes part) and their pending team, and prints them as JSON. The
other commands write what the event manager, the orchestrator, GitHub and the deploy workflow
would write; each of those is tested end to end by its own story.

Local development only: it refuses to run unless the environment is ``local`` or ``test`` and
the database is on this machine (a loopback address).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import make_url

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user
from pathcreators.settings import Environment, Settings, get_settings


def is_loopback(host: str | None) -> bool:
    if not host:
        return False  # a Unix socket or an unset host: not something we can vouch for
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def local_database() -> Database:
    """The database, only if this is a local or test stack whose database is on loopback."""
    environment = get_settings(Settings).environment
    if environment not in (Environment.LOCAL, Environment.TEST):
        raise SystemExit(f"refusing to seed: the environment is {environment.value}, not local")
    settings = DatabaseSettings()
    if settings.database_url is None:
        raise SystemExit("no database configured (.secrets/database_url)")
    host = make_url(settings.database_url.get_secret_value()).host
    if not is_loopback(host):
        raise SystemExit("refusing to seed: the database isn't on this machine (loopback)")
    database = Database.from_settings(settings)
    if database is None:
        raise SystemExit("no database configured (.secrets/database_url)")
    return database


async def run(statements: list[tuple[str, dict[str, Any]]]) -> None:
    database = local_database()
    async with database.session() as db:
        for statement, params in statements:
            await db.execute(text(statement), params)
        await db.commit()
    await database.dispose()


async def setup(tag: str) -> dict[str, str]:
    database = local_database()
    emails = {
        "leader": f"lina.leader+{tag}@example.org",
        "builder": f"daniel.builder+{tag}@example.org",
        "participant": f"maya.participant+{tag}@example.org",
    }
    event_id, team_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
    starts = now + timedelta(days=2)
    async with database.session() as db:
        ids = {}
        for role, email in emails.items():
            user = await get_or_create_user(db, VerifiedIdentity(EMAIL_ISSUER, email, email, True))
            ids[role] = user.id
        await db.flush()
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id, :name,"
                " 'Asia/Beirut', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000, 200, 50)"
            ),
            {
                "id": event_id,
                "name": f"Build Night Beirut {tag}",
                "s": starts,
                "e": starts + timedelta(hours=6),
                "b": starts + timedelta(minutes=30),
                "wc": starts + timedelta(hours=5),
            },
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status)"
                " VALUES (:t, :e, :n, :l, 'pending')"
            ),
            {"t": team_id, "e": event_id, "n": f"Lamplight {tag}", "l": ids["leader"]},
        )
        for role, user_id in ids.items():
            membership = uuid.uuid4()
            await db.execute(
                text(
                    "INSERT INTO memberships (id, team_id, event_id, user_id, role, is_builder)"
                    " VALUES (:m, :t, :e, :u, :r, :b)"
                ),
                {
                    "m": membership,
                    "t": team_id,
                    "e": event_id,
                    "u": user_id,
                    "r": "leader" if role == "leader" else "member",
                    "b": role == "builder",
                },
            )
            if role == "leader":
                await db.execute(
                    text(
                        "INSERT INTO intakes (id, membership_id, skill_level, roles)"
                        " VALUES (gen_random_uuid(), :m, 'experienced', ARRAY['content'])"
                    ),
                    {"m": membership},
                )
        await db.commit()
    await database.dispose()
    return {"team_id": str(team_id), "event_id": str(event_id), **emails}


def approve(team_id: uuid.UUID) -> list[tuple[str, dict[str, Any]]]:
    """The event manager approves; the orchestrator sets up the hosting space and database."""
    short = team_id.hex[:12]
    return [
        (
            "UPDATE teams SET status = 'approved', decided_at = now() WHERE id = :t",
            {"t": team_id},
        ),
        (
            "INSERT INTO team_environments (id, team_id, event_id, state, namespace,"
            " database_name, database_size_state, app_url) SELECT gen_random_uuid(), id,"
            " event_id, 'awaiting_repo', :ns, :dbn, 'unknown', :url FROM teams WHERE id = :t",
            {
                "t": team_id,
                "ns": f"team-{short}",
                "dbn": f"team_{short}",
                "url": f"https://lamplight-{short}.apps.pathcreators.test",
            },
        ),
    ]


def repo(team_id: uuid.UUID) -> list[tuple[str, dict[str, Any]]]:
    """GitHub made the repository; the builder's invitation went out."""
    name = f"lamplight-{team_id.hex[:12]}"
    github_id = int(team_id.hex[:8], 16)
    return [
        (
            "INSERT INTO team_repositories (id, team_id, event_id, name, github_id, full_name,"
            " html_url, requested_at, created_on_github_at) SELECT gen_random_uuid(), id,"
            " event_id, :n, :g, :fn, :url, now(), now() FROM teams WHERE id = :t",
            {
                "t": team_id,
                "n": name,
                "g": github_id,
                "fn": f"faithtech-local/{name}",
                "url": f"https://github.com/faithtech-local/{name}",
            },
        ),
        (
            "UPDATE team_environments SET state = 'ready', repo_url = :url WHERE team_id = :t",
            {"t": team_id, "url": f"https://github.com/faithtech-local/{name}"},
        ),
        (
            "INSERT INTO team_repo_collaborators (id, repository_id, user_id, github_user_id,"
            " github_login, status, invited_at, auto_invite, resend_count, attempts)"
            " SELECT gen_random_uuid(), r.id, m.user_id, i.github_user_id, i.github_username,"
            " 'pending', now(), true, 0, 0 FROM team_repositories r"
            " JOIN memberships m ON m.team_id = r.team_id"
            " JOIN intakes i ON i.membership_id = m.id"
            " WHERE r.team_id = :t AND i.github_verified",
            {"t": team_id},
        ),
    ]


def accept(team_id: uuid.UUID) -> list[tuple[str, dict[str, Any]]]:
    """The builder accepted the invitation on GitHub."""
    return [
        (
            "UPDATE team_repo_collaborators SET status = 'accepted', accepted_at = now(),"
            " accepted_login = github_login WHERE repository_id ="
            " (SELECT id FROM team_repositories WHERE team_id = :t)",
            {"t": team_id},
        )
    ]


def deploy(team_id: uuid.UUID, status: str, run_id: int) -> list[tuple[str, dict[str, Any]]]:
    """The deploy workflow reported a run of the first push to main."""
    return [
        (
            "INSERT INTO deployments (id, team_id, event_id, repository_github_id, commit_sha,"
            " run_id, run_attempt, status, started_at, log_url) SELECT gen_random_uuid(), t.id,"
            " t.event_id, r.github_id, :sha, :run, 1, :s, now(), r.html_url || '/actions'"
            " FROM teams t JOIN team_repositories r ON r.team_id = t.id WHERE t.id = :t"
            " ON CONFLICT (team_id, run_id, run_attempt) DO UPDATE SET status = :s",
            {"t": team_id, "sha": f"{run_id:040x}", "run": run_id, "s": status},
        )
    ]


def main(argv: list[str]) -> None:
    command, *args = argv
    if command == "setup":
        sys.stdout.write(json.dumps(asyncio.run(setup(args[0]))) + "\n")
        return
    team_id = uuid.UUID(args[0])
    statements = {
        "approve": lambda: approve(team_id),
        "repo": lambda: repo(team_id),
        "accept": lambda: accept(team_id),
        "deploy": lambda: deploy(team_id, args[1], int(args[2])),
    }[command]()
    asyncio.run(run(statements))
    sys.stdout.write(json.dumps({"ok": command}) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
