"""``python -m pathcreators.security.auth purge``: delete expired sessions and sign-in emails."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.security.auth.maintenance import purge_expired
from pathcreators.security.auth.settings import AuthSettings


async def _purge() -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    try:
        async with database.session() as db:
            result = await purge_expired(db, idle_seconds=AuthSettings().auth_session_idle_seconds)
    finally:
        await database.dispose()
    sys.stdout.write(
        f"Deleted {result.sessions} expired session(s) and "
        f"{result.sign_in_emails} old sign-in email(s).\n"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.security.auth")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("purge", help="delete expired sessions and old sign-in emails")
    parser.parse_args(argv)
    return asyncio.run(_purge())


if __name__ == "__main__":
    sys.exit(main())
