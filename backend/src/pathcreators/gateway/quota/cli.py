"""See and change a team's AI quota without a deploy (the console screen is E12)::

    cd backend
    uv run python -m pathcreators.gateway.quota show <team_id>
    uv run python -m pathcreators.gateway.quota ensure <team_id>     # create from event defaults
    uv run python -m pathcreators.gateway.quota set <team_id> --budget-usd 25 \\
        [--tokens N] [--requests N] [--rate-per-minute N] [--burst N] [--max-concurrent N]

A budget above the event's spend cap minus the team's fixed costs is refused (E13.S3). A
change is audited (``quota.changed``) and reaches every gateway replica within
``quota_cache_seconds`` (10 s). Usage so far is kept: lowering a budget below it pauses the
team's AI at once.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.domain.pricing.prices import MICROS_PER_USD
from pathcreators.domain.teams.models import Team
from pathcreators.gateway.quota.provision import ai_quota_of, ensure_team_quota
from pathcreators.gateway.quota.views import team_usage
from pathcreators.spend.costs import max_ai_budget_micros

ACTOR = audit.Actor.system("cli")
FIELDS = {
    "tokens": "token_limit",
    "requests": "request_limit",
    "rate_per_minute": "rate_per_minute",
    "burst": "burst",
    "max_concurrent": "max_concurrent",
}


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


def _usd(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"{value!r} is not an amount") from None
    if amount < 0:
        raise argparse.ArgumentTypeError("the budget can't be negative")
    return amount


async def _run(args: argparse.Namespace) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        async with database.session() as db:
            team = await db.get(Team, args.team_id)
            if team is None:
                _out(f"There's no team {args.team_id}.")
                return 1
            if args.command == "ensure":
                quota = await ensure_team_quota(db, team.id)
                await db.commit()
                if quota is None:
                    _out("The team isn't approved, so it gets no AI quota.")
                    return 1
            elif args.command == "set":
                quota = await ai_quota_of(db, team.id)
                if quota is None:
                    _out("The team has no AI quota yet. Run `ensure` first (it must be approved).")
                    return 1
                changes: dict[str, int] = {}
                if args.budget_usd is not None:
                    changes["budget_micros"] = int(args.budget_usd * MICROS_PER_USD)
                    event = await db.get(Event, team.event_id)
                    most = await max_ai_budget_micros(db, event, team.id) if event else 0
                    if changes["budget_micros"] > most:  # E13.S3: the cap minus fixed costs
                        most_usd = most / MICROS_PER_USD
                        _out(
                            f"The most AI budget this team can have is ${most_usd:,.2f}: the"
                            " event's spend cap minus its hosting, database and build costs."
                        )
                        return 2
                for flag, column in FIELDS.items():
                    value = getattr(args, flag)
                    if value is not None:
                        changes[column] = value
                if not changes:
                    _out("Nothing to change: pass at least one option.")
                    return 2
                before = {k: getattr(quota, k) for k in changes}
                for column, value in changes.items():
                    setattr(quota, column, value)
                quota.source = "manual"
                await audit.record(
                    db,
                    actor=ACTOR,
                    action="quota.changed",
                    target_type="team_quota",
                    target_id=quota.id,
                    event_id=team.event_id,
                    team_id=team.id,
                    details={"before": before, "after": changes},
                )
                await db.commit()
            view = await team_usage(db, team)
            _out(f"{view.team_name}: {view.message}")
            _out(
                f"  budget ${view.budget_usd:.2f} (cap ${view.spend_cap_usd}), used "
                f"${view.used_usd:.4f}; tokens {view.tokens_used}/{view.tokens_limit}; "
                f"requests {view.requests_used}/{view.requests_limit}; "
                f"{view.rate_per_minute}/min, {view.max_concurrent} at once"
            )
            return 0
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.gateway.quota",
        description="Show, create or change a team's AI quota.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("show", "show the team's quota and usage"), ("ensure", "create it")):
        sub.add_parser(name, help=text).add_argument("team_id", type=uuid.UUID)
    change = sub.add_parser("set", help="change the team's limits")
    change.add_argument("team_id", type=uuid.UUID)
    change.add_argument("--budget-usd", type=_usd, help="the AI budget, US dollars")
    for flag in FIELDS:
        change.add_argument(f"--{flag.replace('_', '-')}", dest=flag, type=int)
    return asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
