"""Register and switch upstreams without a deploy (also: the console's "Upstreams and routing"
panel and ``/api/admin/routing``)::

    cd backend
    uv run python -m pathcreators.domain.upstreams list
    uv run python -m pathcreators.domain.upstreams add anthropic-1 --type anthropic_api \\
        --base-url https://api.anthropic.com --credential anthropic-key-1 --tier 1
    uv run python -m pathcreators.domain.upstreams add bedrock-1 --type cloud_claude \\
        --base-url https://bedrock-runtime.us-east-1.amazonaws.com --credential aws-bedrock \\
        --tier 2 --setting provider=bedrock --setting region=us-east-1
    uv run python -m pathcreators.domain.upstreams disable anthropic-1
    uv run python -m pathcreators.domain.upstreams enable anthropic-1

The credential is named, never passed: store it first in the console ("AI provider keys")
or with ``python -m pathcreators.security.credentials put``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from sqlalchemy import select

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.upstreams.service import (
    list_upstreams,
    register_upstream,
    set_upstream_enabled,
)
from pathcreators.domain.upstreams.spec import UPSTREAM_TYPES, UnsupportedUpstreamTypeError
from pathcreators.gateway.providers.routing import bump_routing_version
from pathcreators.security.credentials.models import OrgCredential
from pathcreators.settings import get_settings

ACTOR = audit.Actor.system("cli")


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


async def _changed() -> None:
    url = get_settings().redis_url
    await bump_routing_version(url.get_secret_value() if url is not None else None)


async def _run(args: argparse.Namespace) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        async with database.session() as db:
            if args.command == "list":
                for u in await list_upstreams(db):
                    state = "on " if u.enabled else "off"
                    _out(f"{state} tier {u.tier}  {u.name:<20} {u.type.value:<15} {u.base_url}")
                return 0
            if args.command in ("enable", "disable"):
                row = await set_upstream_enabled(
                    db, args.name, args.command == "enable", actor=ACTOR
                )
                if row is None:
                    _out(f"There's no upstream named {args.name}.")
                    return 1
                await db.commit()
                await _changed()
                _out(f"{args.name} is now {'enabled' if row.enabled else 'disabled'}.")
                return 0
            credential_id = None
            if args.credential:
                credential_id = (
                    await db.execute(
                        select(OrgCredential.id).where(OrgCredential.name == args.credential)
                    )
                ).scalar_one_or_none()
                if credential_id is None:
                    _out(f"There's no credential named {args.credential}. Store it first.")
                    return 1
            await register_upstream(
                db,
                name=args.name,
                type=args.type,
                base_url=args.base_url,
                credential_id=credential_id,
                tier=args.tier,
                models=args.model or (),
                settings=dict(kv.split("=", 1) for kv in args.setting or ()),
                actor=ACTOR,
            )
            await db.commit()
            await _changed()
            _out(f"Registered {args.name} ({args.type}, tier {args.tier}).")
            return 0
    except (UnsupportedUpstreamTypeError, ValueError) as error:
        _out(str(error))
        return 2
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.domain.upstreams",
        description="List, add, enable or disable AI gateway upstreams.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show every upstream")
    add = sub.add_parser("add", help="register an upstream")
    add.add_argument("name")
    # Not argparse `choices`: an unsupported type (e.g. subscription) gets the ADR-010 message.
    add.add_argument("--type", required=True, help=f"one of: {', '.join(UPSTREAM_TYPES)}")
    add.add_argument("--base-url", required=True)
    add.add_argument("--credential", help="name of a stored org credential")
    add.add_argument("--tier", type=int, default=1)
    add.add_argument("--model", action="append", help="model pattern offered (repeatable)")
    add.add_argument(
        "--setting",
        action="append",
        help="adapter setting key=value, e.g. provider=bedrock, region=us-east-1 (repeatable)",
    )
    for name in ("enable", "disable"):
        sub.add_parser(name, help=f"{name} an upstream").add_argument("name")
    return asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
