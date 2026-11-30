"""``python -m pathcreators.security.device``: revoke builder tokens by hand.

    python -m pathcreators.security.device revoke --team <team-id> [--user <email>]

Revokes every live token for the team (or only that person's). Audited as the ``cli`` system
actor. The gateway stops accepting them within ``builder_token_cache_seconds``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.users.service import find_user_by_email
from pathcreators.gateway.access import revocations
from pathcreators.security.device.models import RevokedReason
from pathcreators.security.device.service import revoke_tokens


async def _revoke(team_id: uuid.UUID, email: str | None) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    try:
        async with database.session() as db:
            user_id = None
            if email is not None:
                user = await find_user_by_email(db, email)
                if user is None:
                    sys.stdout.write("No account with that email address.\n")
                    return 1
                user_id = user.id
            count = await revoke_tokens(
                db,
                team_id=team_id,
                user_id=user_id,
                reason=RevokedReason.ADMIN,
                now=datetime.now(UTC),
                actor=audit.Actor.system("cli"),
            )
            await db.commit()
            await revocations.announce(db)  # every gateway replica drops them now
    finally:
        await database.dispose()
    sys.stdout.write(f"Revoked {count} builder token(s).\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.security.device")
    sub = parser.add_subparsers(dest="command", required=True)
    revoke = sub.add_parser("revoke", help="revoke builder tokens for a team (or one person)")
    revoke.add_argument("--team", required=True, type=uuid.UUID, help="team id")
    revoke.add_argument("--user", help="only this person's tokens (their email address)")
    args = parser.parse_args(argv)
    return asyncio.run(_revoke(args.team, args.user))
