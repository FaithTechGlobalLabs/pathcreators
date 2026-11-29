"""``python -m pathcreators.domain.boards``: look at and repair team boards by hand.

* ``status [--event ID]``: each team's board state as JSON lines (no links: they grant edit).
* ``sync [--event ID]``: give every approved team without a ready board one now, and close the
  board of every withdrawn or rejected team that isn't confirmed closed (``archive_failed``).
  Use it once Miro is set up (go-live G-21: teams approved before then are ``not_configured``),
  or after a failure's cause is fixed. Each team is its own transaction; safe to run again.
* ``replace --team ID``: a new board link for a team (the old link stops working), as the
  leader's button does, for an admin acting on the leader's request.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from collections.abc import Sequence

from sqlalchemy import select

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.boards import service
from pathcreators.domain.boards.models import BoardState, TeamBoard
from pathcreators.domain.teams.models import Team
from pathcreators.integrations.miro import MiroError
from pathcreators.integrations.miro.runtime import close_team_boards


async def status(database: Database, event_id: uuid.UUID | None) -> int:
    async with database.session() as db:
        query = select(Team, TeamBoard).outerjoin(TeamBoard, TeamBoard.team_id == Team.id)
        if event_id is not None:
            query = query.where(Team.event_id == event_id)
        for team, row in (await db.execute(query.order_by(Team.created_at))).all():
            sys.stdout.write(
                json.dumps(
                    {
                        "team_id": str(team.id),
                        "team_status": team.status,
                        "board": row.state if row else None,
                        "mode": row.mode if row else None,
                        "last_error": row.last_error if row else None,
                    }
                )
                + "\n"
            )
    return 0


async def sync(database: Database, event_id: uuid.UUID | None) -> int:
    async with database.session() as db:
        to_make = await service.teams_needing_boards(db, event_id=event_id)
        to_close = await service.teams_needing_archive(db, event_id=event_id)
    left = 0
    for team_id, close in [(t, False) for t in to_make] + [(t, True) for t in to_close]:
        async with database.session() as db:
            step = service.archive_board if close else service.ensure_board
            row = await step(db, team_id, attempt=service.Attempt(final=True))
            await db.commit()
        state = row.state if row else "skipped"
        wanted = BoardState.ARCHIVED.value if close else BoardState.READY.value
        left += state not in (wanted, "skipped")
        sys.stdout.write(f"{team_id}: {state}\n")
    sys.stdout.write(
        f"{len(to_make)} board(s) to make, {len(to_close)} to close; {left} still need attention.\n"
    )
    return 1 if left else 0


async def replace(database: Database, team_id: uuid.UUID) -> int:
    async with database.session() as db:
        try:
            row = await service.replace_board(db, team_id, actor=audit.Actor.system("cli"))
        except (service.BoardRequestError, MiroError) as exc:
            sys.stdout.write(f"{team_id}: {exc.message}\n")
            return 1
        await db.commit()
    sys.stdout.write(f"{team_id}: new board ready, old link turned off ({row.state}).\n")
    return 0


async def run(args: argparse.Namespace) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    try:
        if args.command == "replace":
            return await replace(database, uuid.UUID(args.team))
        event_id = uuid.UUID(args.event) if args.event else None
        if args.command == "status":
            return await status(database, event_id)
        return await sync(database, event_id)
    finally:
        await close_team_boards()
        await database.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.domain.boards")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("status", "each team's board state"),
        ("sync", "make boards for approved teams that have none ready"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--event", help="only this event's teams (its id)")
    p = sub.add_parser("replace", help="a new board link for a team; the old one stops working")
    p.add_argument("--team", required=True, help="the team's id")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run(build_parser().parse_args(argv)))
