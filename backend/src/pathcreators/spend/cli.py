"""Show and change the cost model's prices without a deploy (``PUT /api/spend/prices/{key}``
does the same for admins)::

    cd backend
    uv run python -m pathcreators.spend list
    uv run python -m pathcreators.spend set ci_usd_per_minute 0.008 --confirmed \\
        [--note "GitHub invoice, Nov"] [--yes]

``set`` first shows what would change (the events not yet open whose team budgets follow, and
any whose cap would no longer cover a team's fixed costs) and asks before saving, unless
``--yes``. Saving is audited (``spend.price_set``). Events already open keep their prices.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.spend.service import PriceChange, UnknownPriceError, list_prices, set_price

ACTOR = audit.Actor.system("cli")


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


def _number(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number") from None


def _show(change: PriceChange, *, dry_run: bool) -> None:
    verb = "would change" if dry_run else "changed"
    if not change.events:
        _out("No team budgets change: no event that hasn't opened yet is affected.")
    for event in change.events:
        _out(f"{event.name}:")
        for t in event.teams:
            moved = f"${t.budget_from_usd:,.2f} -> ${t.budget_to_usd:,.2f}"
            _out(f"  {t.team_name}: AI budget {verb} {moved}")
        if event.over_cap:
            _out("  Warning: its spend cap no longer covers a team's fixed costs.")


async def _set(args: argparse.Namespace, *, dry_run: bool) -> PriceChange | None:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return None
    try:
        async with database.session() as db:
            change = await set_price(
                db,
                args.key,
                args.value,
                confirmed=args.confirmed,
                note=args.note,
                actor=ACTOR,
                now=datetime.now(UTC),
            )
            if dry_run:
                await db.rollback()
            else:
                await db.commit()
            return change
    finally:
        await database.dispose()


async def _list() -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        async with database.session() as db:
            for p in await list_prices(db):
                flag = "estimate" if p.estimate else "confirmed"
                _out(f"{p.key:<30} {p.value:>12g}  {p.unit} ({flag})")
        return 0
    finally:
        await database.dispose()


def _run(args: argparse.Namespace) -> int:
    if args.command == "list":
        return asyncio.run(_list())
    try:
        if not args.yes:
            preview = asyncio.run(_set(args, dry_run=True))
            if preview is None:
                return 2
            _show(preview, dry_run=True)
            if input(f"Set {args.key} to {args.value}? [y/N] ").strip().lower() not in ("y", "yes"):
                _out("Nothing changed.")
                return 1
        change = asyncio.run(_set(args, dry_run=False))
    except UnknownPriceError:
        _out(f"There is no price called {args.key!r}. Run `list` to see them.")
        return 2
    except ValueError as error:
        _out(str(error))
        return 2
    if change is None:
        return 2
    _out(f"Set {args.key} to {args.value} ({change.price.unit}).")
    if args.yes:
        _show(change, dry_run=False)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.spend",
        description="List the cost model's prices, or change one.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show every price, and whether it is still an estimate")
    put = sub.add_parser("set", help="change one price (audited)")
    put.add_argument("key", help="the price's name, from `list`")
    put.add_argument("value", type=_number)
    put.add_argument("--confirmed", action="store_true", help="a real price, not an estimate")
    put.add_argument("--note")
    put.add_argument("--yes", action="store_true", help="save without showing what changes first")
    return _run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
