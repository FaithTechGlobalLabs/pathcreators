"""Seed a team for the design inspiration demo (E10.S3).

Run from ``backend/`` against the local stack's database (``.secrets/database_url``):

    uv run --frozen python ../frontend/e2e/inspiration-demo/seed.py setup <tag>

It makes an event whose build window is open now with a design quota of 3 searches per team,
three people (Lina leads, Daniel builds, Maya takes part, not a builder) on an approved team,
and prints them as JSON. Signing in and searching happen in the browser.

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

from sqlalchemy import text
from sqlalchemy.engine import make_url

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user
from pathcreators.settings import Environment, Settings, get_settings

DESIGN_QUOTA = 3


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def local_database() -> Database:
    environment = get_settings(Settings).environment
    if environment not in (Environment.LOCAL, Environment.TEST):
        raise SystemExit(f"refusing to seed: the environment is {environment.value}, not local")
    settings = DatabaseSettings()
    if settings.database_url is None:
        raise SystemExit("no database configured (.secrets/database_url)")
    if not is_loopback(make_url(settings.database_url.get_secret_value()).host):
        raise SystemExit("refusing to seed: the database isn't on this machine (loopback)")
    database = Database.from_settings(settings)
    if database is None:
        raise SystemExit("no database configured (.secrets/database_url)")
    return database


async def setup(tag: str) -> dict[str, str]:
    database = local_database()
    emails = {
        "leader": f"lina.leader+{tag}@example.org",
        "builder": f"daniel.builder+{tag}@example.org",
        "participant": f"maya.participant+{tag}@example.org",
    }
    event_id, team_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC).replace(microsecond=0)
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
                " 'Asia/Beirut', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000, :q, 50)"
            ),
            {
                "id": event_id,
                "name": f"Build Night Beirut {tag}",
                "s": now - timedelta(hours=1),
                "e": now + timedelta(hours=5),
                "b": now - timedelta(minutes=30),
                "wc": now + timedelta(hours=4),
                "q": DESIGN_QUOTA,
            },
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status, decided_at)"
                " VALUES (:t, :e, :n, :l, 'approved', now())"
            ),
            {"t": team_id, "e": event_id, "n": f"Lamplight {tag}", "l": ids["leader"]},
        )
        for role, user_id in ids.items():
            await db.execute(
                text(
                    "INSERT INTO memberships (id, team_id, event_id, user_id, role, is_builder)"
                    " VALUES (gen_random_uuid(), :t, :e, :u, :r, :b)"
                ),
                {
                    "t": team_id,
                    "e": event_id,
                    "u": user_id,
                    "r": "leader" if role == "leader" else "member",
                    "b": role == "builder",
                },
            )
        await db.commit()
    await database.dispose()
    return {"team_id": str(team_id), "event_id": str(event_id), **emails}


def main(argv: list[str]) -> None:
    command, *args = argv
    if command != "setup" or len(args) != 1:
        raise SystemExit("usage: seed.py setup <tag>")
    sys.stdout.write(json.dumps(asyncio.run(setup(args[0]))) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
