"""Show and change model prices without a deploy (or use the admin screen, E12.S4)::

    cd backend
    uv run python -m pathcreators.domain.pricing list
    uv run python -m pathcreators.domain.pricing set 'claude-opus-5-5*' --input 4 --output 20 \\
        --cache-read 0.2 --from 2027-01-01T00:00:00Z [--upstream vertex-1] [--note "..."]

Prices are US dollars per million tokens. ``set`` adds a row (history is kept); the gateway
picks it up within a minute, from ``--from`` on.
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
from pathcreators.domain.pricing.service import add_price, list_prices

ACTOR = audit.Actor.system("cli")


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


def _money(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number") from None


def _when(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not an ISO date and time") from None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def _run(args: argparse.Namespace) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        async with database.session() as db:
            if args.command == "list":
                for p in await list_prices(db):
                    _out(
                        f"{p.model:<22} {p.upstream:<10} from {p.effective_from:%Y-%m-%d %H:%M}"
                        f"  in {p.input_usd_per_mtok:>9}  out {p.output_usd_per_mtok:>9}"
                        f"  cache w {p.cache_write_usd_per_mtok:>9}"
                        f"  r {p.cache_read_usd_per_mtok:>9}  (USD / 1M tokens)"
                    )
                return 0
            await add_price(
                db,
                model=args.model,
                upstream=args.upstream,
                input_usd=args.input,
                output_usd=args.output,
                cache_write_usd=args.cache_write,
                cache_read_usd=args.cache_read,
                effective_from=args.effective_from or datetime.now(UTC),
                note=args.note,
                actor=ACTOR,
            )
            await db.commit()
            _out(f"Added a price for {args.model} (upstream {args.upstream}).")
            return 0
    except ValueError as error:
        _out(str(error))
        return 2
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.domain.pricing",
        description="List model prices, or add a new one (USD per million tokens).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show every price row")
    add = sub.add_parser("set", help="add a price row (history is kept)")
    add.add_argument("model", help="model id or pattern, e.g. 'claude-opus-5-5*'")
    add.add_argument("--input", type=_money, required=True)
    add.add_argument("--output", type=_money, required=True)
    add.add_argument("--cache-write", type=_money, help="default: 1.25 x input")
    add.add_argument("--cache-read", type=_money, help="default: 0.1 x input")
    add.add_argument("--from", dest="effective_from", type=_when, help="default: now")
    add.add_argument("--upstream", default="*", help="upstream name or pattern (default *)")
    add.add_argument("--note")
    return asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
