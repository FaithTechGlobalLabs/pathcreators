"""``python -m pathcreators.outbox``: look at and drive the outbox by hand.

* ``list [--type team.approved] [--limit 20]``: the newest events and their state (the "job
  log" until the job runner's dashboard exists).
* ``dispatch``: dispatch everything that is due now.
* ``retry <outbox-id>``: give a failed event a fresh set of attempts.
* ``replay --type T --since DATE --subscriber NAME``: run a subscriber added later for past
  events it never saw (``replay.py``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select, update

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.outbox.dispatcher import drain
from pathcreators.outbox.models import OutboxDelivery, OutboxEvent
from pathcreators.outbox.replay import ReplayError, replay


def _database() -> Database | None:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
    return database


def _state(row: OutboxEvent) -> str:
    if row.dispatched_at is not None:
        return "dispatched"
    if row.failed_at is not None:
        return "failed"
    if row.claimed_until is not None:
        return "running"
    return "retrying" if row.attempts else "waiting"


async def _list(database: Database, type_: str | None, limit: int) -> int:
    async with database.session() as db:
        query = select(OutboxEvent).order_by(OutboxEvent.seq.desc()).limit(limit)
        if type_:
            query = query.where(OutboxEvent.type == type_)
        rows = (await db.execute(query)).scalars().all()
        for row in rows:
            delivered = (
                (
                    await db.execute(
                        select(OutboxDelivery.subscriber)
                        .where(OutboxDelivery.outbox_event_id == row.id)
                        .order_by(OutboxDelivery.subscriber)
                    )
                )
                .scalars()
                .all()
            )
            line = {
                "seq": row.seq,
                "id": str(row.id),
                "type": row.type,
                "aggregate": f"{row.aggregate_type}:{row.aggregate_id}"
                if row.aggregate_id
                else None,
                "state": _state(row),
                "attempts": row.attempts,
                "occurred_at": row.occurred_at.isoformat(),
                "payload": row.payload,
                "delivered_to": list(delivered),
                "last_error": row.last_error,
            }
            sys.stdout.write(json.dumps(line) + "\n")
    return 0


async def _dispatch(database: Database) -> int:
    report = await drain(database)
    sys.stdout.write(
        f"Claimed {report.claimed}, dispatched {report.dispatched}, retrying "
        f"{report.retrying}, failed {report.failed}.\n"
    )
    return 1 if report.failed else 0


async def _retry(database: Database, outbox_id: uuid.UUID) -> int:
    async with database.session() as db:
        changed = await db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == outbox_id, OutboxEvent.failed_at.is_not(None))
            .values(
                failed_at=None,
                attempts=0,
                claimed_until=None,
                next_attempt_at=OutboxEvent.occurred_at,
            )
            .returning(OutboxEvent.id)
        )
        found = changed.first() is not None
        await db.commit()
    if not found:
        sys.stdout.write("No failed outbox event with that id.\n")
        return 1
    return await _dispatch(database)


async def _replay(database: Database, type_: str, since: datetime, subscriber: str) -> int:
    try:
        report = await replay(database, type_=type_, since=since, subscriber=subscriber)
    except ReplayError as error:
        sys.stdout.write(f"{error}\n")
        return 2
    sys.stdout.write(
        f"Replayed {report.delivered} event(s) to {subscriber}; {report.failed} failed, "
        f"{report.skipped} held back behind a failure.\n"
    )
    for line in report.errors:
        sys.stdout.write(f"  {line}\n")
    return 1 if report.failed else 0


def _since(value: str) -> datetime:
    """``2026-12-01`` or a full ISO time; without a zone it is UTC."""
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _run(args: argparse.Namespace) -> int:
    database = _database()
    if database is None:
        return 2
    try:
        if args.command == "list":
            return await _list(database, args.type, args.limit)
        if args.command == "dispatch":
            return await _dispatch(database)
        if args.command == "replay":
            return await _replay(database, args.type, args.since, args.subscriber)
        return await _retry(database, args.outbox_id)
    finally:
        await database.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.outbox")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="the newest domain events and their state")
    listing.add_argument("--type", help="only this type, e.g. team.approved")
    listing.add_argument("--limit", type=int, default=20)
    sub.add_parser("dispatch", help="dispatch every event that is due now")
    again = sub.add_parser("replay", help="run a new subscriber for past events")
    again.add_argument("--type", required=True, help="e.g. team.approved")
    again.add_argument("--since", required=True, type=_since, help="date or ISO time (UTC)")
    again.add_argument("--subscriber", required=True, help="the subscriber's name")
    retry = sub.add_parser("retry", help="try a failed event again")
    retry.add_argument("outbox_id", type=uuid.UUID)
    return parser


async def run(args: argparse.Namespace) -> int:
    """The command ``args`` names, against the database in the settings."""
    return await _run(args)


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run(build_parser().parse_args(argv)))
