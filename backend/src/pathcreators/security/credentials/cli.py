"""Operator commands for the org-credential store. Values are read from a file or stdin, never
from the command line (it would land in shell history and ``ps``), and never printed::

    cd backend
    uv run python -m pathcreators.security.credentials list
    uv run python -m pathcreators.security.credentials put anthropic-key-1 \\
        --kind anthropic_api_key --from-file ../.secrets/anthropic_api_key
    uv run python -m pathcreators.security.credentials rotate anthropic-key-1 --from-file -
    uv run python -m pathcreators.security.credentials rewrap     # master-key rotation, step 3

    # staging / production
    kubectl -n pathcreators-system exec -i deploy/pathcreators-api -- \\
        python -m pathcreators.security.credentials rewrap

Master-key rotation: see ``crypto.py`` (new key in, previous kept, restart api + gateway,
rewrap, drop the previous key, restart). The admin screen (AI gateway settings, "Keys") does
the same as ``put`` and ``rotate``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import SecretStr
from sqlalchemy import select

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.security.credentials.crypto import MasterKeyError
from pathcreators.security.credentials.models import CREDENTIAL_KINDS, OrgCredential
from pathcreators.security.credentials.notify import credentials_changed
from pathcreators.security.credentials.service import CredentialError, CredentialStore
from pathcreators.security.credentials.settings import CredentialSettings

ACTOR = audit.Actor.system("cli")


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


def _read_value(source: str) -> SecretStr:
    if source == "-":
        return SecretStr(sys.stdin.read())
    return SecretStr(Path(source).read_text())


async def _run(args: argparse.Namespace) -> int:
    try:
        store = CredentialStore(CredentialSettings().keyring())
    except MasterKeyError as error:
        _out(str(error))
        return 2
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        async with database.session() as db:
            if args.command == "list":
                for c in await store.list(db):
                    _out(f"{c.name:<24} {c.kind:<18} v{c.version}  {c.kek_id}")
                return 0
            if args.command == "rewrap":
                changed = await store.rewrap_all(db, actor=ACTOR)
                await db.commit()
                await credentials_changed()
                _out(f"Re-sealed {changed} credential(s) under {store.keyring.active.kid}.")
                return 0
            value = _read_value(args.from_file)
            if args.command == "put":
                created = await store.create(
                    db,
                    name=args.name,
                    kind=args.kind,
                    value=value,
                    description=args.description,
                    actor=ACTOR,
                )
                await db.commit()
                _out(f"Stored {created.name} (v1). Its id is {created.id}.")
                return 0
            found = (
                await db.execute(select(OrgCredential).where(OrgCredential.name == args.name))
            ).scalar_one_or_none()
            if found is None:
                _out(f"There's no credential named {args.name}.")
                return 1
            rotated = await store.rotate(db, found.id, value=value, actor=ACTOR)
            await db.commit()
            await credentials_changed()
            _out(f"Rotated {rotated.name}: now v{rotated.version}.")
            return 0
    except CredentialError as error:
        _out(error.message)
        return 2
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.security.credentials",
        description="Manage encrypted org credentials (values are never printed).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="names, kinds and versions (never values)")
    put = sub.add_parser("put", help="add a credential")
    put.add_argument("name")
    put.add_argument("--kind", required=True, choices=CREDENTIAL_KINDS)
    put.add_argument("--description", default="")
    put.add_argument("--from-file", required=True, help="file holding the value, or - for stdin")
    rotate = sub.add_parser("rotate", help="replace a credential's value")
    rotate.add_argument("name")
    rotate.add_argument("--from-file", required=True, help="file holding the value, or - for stdin")
    sub.add_parser("rewrap", help="re-seal every credential under the current master key")
    return asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
