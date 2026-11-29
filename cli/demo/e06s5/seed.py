"""Seed an event whose AI window is open, with an approved team and one builder.

Run from backend/ (it reads .secrets/ like the API): ``uv run python ../cli/demo/e06s5/seed.py``.
Prints the builder's user id. Local demo data only.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.identity import EMAIL_ISSUER, VerifiedIdentity
from pathcreators.domain.users.service import get_or_create_user


async def main() -> None:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        raise SystemExit("no database_url")
    run_id = os.environ.get("PC_DEMO_RUN", "0")
    async with database.session() as db:
        people = {}
        for role in ("leader", "builder"):
            email = f"maya.{role}+{run_id}@example.org"
            people[role] = await get_or_create_user(
                db, VerifiedIdentity(EMAIL_ISSUER, email, email, True)
            )
        await db.flush()
        event_id, team_id = uuid.uuid4(), uuid.uuid4()
        now = datetime.now(UTC).replace(microsecond=0)
        await db.execute(
            text(
                "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
                " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
                " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:id,"
                " 'Build Night Beirut', 'Asia/Beirut', :s, :e, :b, :s, :wc, 10, 6, 2000000, 2000,"
                " 200, 50)"
            ),
            {
                "id": event_id,
                "s": now - timedelta(hours=1),
                "e": now + timedelta(hours=5),
                "b": now - timedelta(minutes=30),
                "wc": now + timedelta(hours=4),
            },
        )
        await db.execute(
            text(
                "INSERT INTO teams (id, event_id, name, leader_user_id, status, decided_at)"
                " VALUES (:t, :e, 'Lamplight', :l, 'approved', now())"
            ),
            {"t": team_id, "e": event_id, "l": people["leader"].id},
        )
        for user, role, is_builder in (
            (people["leader"], "leader", False),
            (people["builder"], "member", True),
        ):
            await db.execute(
                text(
                    "INSERT INTO memberships (id, team_id, event_id, user_id, role, is_builder)"
                    " VALUES (gen_random_uuid(), :t, :e, :u, :r, :b)"
                ),
                {"t": team_id, "e": event_id, "u": user.id, "r": role, "b": is_builder},
            )
        await db.commit()
    await database.dispose()
    sys.stdout.write(f"{people['builder'].id}\n")


asyncio.run(main())
