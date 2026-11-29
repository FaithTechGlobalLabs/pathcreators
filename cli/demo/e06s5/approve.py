"""Approve a pending ``creator login`` code for a builder, as the browser approval page does.

Stands in for the person clicking Approve (E06.S1's Playwright demo covers the page itself).
Run from backend/: ``uv run python ../cli/demo/e06s5/approve.py WDJB-MJHT <builder user id>``.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import UTC, datetime

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.security.device.service import approve, builder_options, find_by_user_code
from pathcreators.security.device.settings import DeviceAuthSettings
from pathcreators.security.device.tokens import normalise_user_code
from pathcreators.settings import get_settings


async def main(user_code: str, user_id: uuid.UUID) -> None:
    settings = get_settings(DeviceAuthSettings)
    pepper = settings.pepper()
    code = normalise_user_code(user_code)
    if pepper is None or code is None:
        raise SystemExit("no builder_token_pepper, or not a user code")
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        raise SystemExit("no database_url")
    now = datetime.now(UTC)
    async with database.session() as db:
        row = await find_by_user_code(db, pepper, code, now=now, for_update=True)
        if isinstance(row, str):
            raise SystemExit(f"code not pending: {row}")
        choices, _ = await builder_options(
            db, user_id, now=now, grace=settings.grace(), hard_cap=settings.hard_cap()
        )
        if not choices:
            raise SystemExit("the builder has no team to sign in for")
        await approve(db, row, user_id=user_id, choice=choices[0], now=now)
        await db.commit()
    await database.dispose()
    sys.stdout.write(f"approved {user_code} for team {choices[0].team_name}\n")


asyncio.run(main(sys.argv[1], uuid.UUID(sys.argv[2])))
