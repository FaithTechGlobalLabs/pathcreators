"""``python -m pathcreators.console_overview seed-demo``: add a realistic 50-team event to the
database in ``.secrets/database_url`` for the console overview demo (E12.S1). See ``demo.py``.

    cd backend
    uv run python -m pathcreators.console_overview seed-demo --manager sam@example.org

``--manager`` must have signed in once; they become a manager of the new event. Local stacks
only: it refuses unless the environment is ``local`` or ``test`` and the database host is a
loopback address, and it only adds rows, never changes or removes any.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from pathcreators.console_overview.demo import (
    DemoSeedRefusedError,
    grant_demo_manager,
    seed_event,
)
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings


async def _seed(args: argparse.Namespace) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stderr.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    try:
        async with database.session() as db:
            seeded = await seed_event(
                db, now=datetime.now(UTC), teams=args.teams, members=args.members, name=args.name
            )
            if args.manager:
                await grant_demo_manager(db, args.manager, seeded.event_id)
            await db.commit()
    except (LookupError, DemoSeedRefusedError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    finally:
        await database.dispose()
    sys.stdout.write(
        json.dumps(
            {
                "event_id": str(seeded.event_id),
                "teams": len(seeded.team_ids),
                "needs_attention": seeded.needing_attention,
            }
        )
        + "\n"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.console_overview")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser("seed-demo", help="add a realistic event for the console demo")
    seed.add_argument("--teams", type=int, default=50)
    seed.add_argument("--members", type=int, default=6)
    seed.add_argument("--name", default=None, help="the event's name (default: Console demo …)")
    seed.add_argument("--manager", default=None, help="email of an account to make its manager")
    args = parser.parse_args(argv)
    return asyncio.run(_seed(args))


if __name__ == "__main__":
    sys.exit(main())
