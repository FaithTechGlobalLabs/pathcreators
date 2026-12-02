"""Export or delete a member's data, and apply retention, for FaithTech admins (NFR-11).

Run it where the API runs, with the same database settings::

    # local (reads .secrets/database_url)
    cd backend
    uv run python -m pathcreators.privacy check --email maya@example.org
    uv run python -m pathcreators.privacy export --email maya@example.org --out maya.json
    uv run python -m pathcreators.privacy delete --email maya@example.org --yes
    uv run python -m pathcreators.privacy policies
    uv run python -m pathcreators.privacy retention --dry-run
    uv run python -m pathcreators.privacy retention [--policy intake.needs ...]

    # staging / production
    kubectl -n pathcreators-system exec deploy/pathcreators-api -- \\
        python -m pathcreators.privacy export --email maya@example.org --out - > maya.json

``export`` writes the file readable by you only (``--out -`` writes to stdout). ``delete`` does
what the member's own "Delete my account" does, with the same guards, and needs ``--yes``.
Both are audited as the system actor ``admin-command``, by user id, never by address. The
worker finishes the rest within a minute (builder tokens, repository access).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain import audit
from pathcreators.domain.teams.service import TeamError
from pathcreators.domain.users.identity import InvalidEmailError
from pathcreators.domain.users.service import find_user_by_email
from pathcreators.privacy.erasure import (
    DeletionBlockedError,
    delete_account,
    deletion_blockers,
)
from pathcreators.privacy.export import build_export
from pathcreators.privacy.retention import (
    UnknownPolicyError,
    run_retention,
    select_policies,
)

ACTOR = audit.Actor.system("admin-command")


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


def _err(line: str) -> None:
    sys.stderr.write(line + "\n")


async def _user_id(db: AsyncSession, email: str) -> uuid.UUID | None:
    user = await find_user_by_email(db, email)
    if user is None:
        _err("Nobody signs in with that address. Check it and try again.")
        return None
    return user.id


def _write_private(path: str, data: str) -> None:
    """Create the file readable and writable by its owner only (it holds personal data)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(data)
    Path(path).chmod(0o600)


async def _export(db: AsyncSession, email: str, out: str) -> int:
    user_id = await _user_id(db, email)
    if user_id is None:
        return 1
    document = await build_export(db, user_id, now=datetime.now(UTC))
    await audit.record(
        db,
        actor=ACTOR,
        action="account.exported",
        target_type="user",
        target_id=user_id,
        details={"via": "admin-command", "sections": sorted(document)},
    )
    await db.commit()
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    if out == "-":
        sys.stdout.write(text)
    else:
        _write_private(out, text)
        _err(f"Wrote the export to {out} (readable by you only). Delete it once it is sent.")
    return 0


async def _check(db: AsyncSession, email: str) -> int:
    user_id = await _user_id(db, email)
    if user_id is None:
        return 1
    blockers = await deletion_blockers(db, user_id, now=datetime.now(UTC))
    if not blockers:
        _out("This account can be deleted now.")
        return 0
    _out("This account can't be deleted yet. The member sees:")
    for b in blockers:
        _out(f"  - [{b.code}] {b.message}")
    return 1


async def _delete(db: AsyncSession, email: str, yes: bool) -> int:
    user_id = await _user_id(db, email)
    if user_id is None:
        return 1
    if not yes:
        _out(
            "This deletes the account, takes it off its teams and removes its personal data. "
            "Audit entries stay, under a pseudonym. Run again with --yes to do it."
        )
        return 1
    try:
        deletion = await delete_account(db, user_id, now=datetime.now(UTC), by=ACTOR)
    except DeletionBlockedError as exc:
        await db.rollback()
        _out("This account can't be deleted yet. The member sees:")
        for b in exc.blockers:
            _out(f"  - [{b.code}] {b.message}")
        return 1
    except TeamError as exc:
        await db.rollback()
        _out(f"Nothing was deleted: {exc.message}")
        return 1
    await db.commit()
    counts = ", ".join(f"{k}={v}" for k, v in deletion.counts.items())
    _out(f"Deleted. The audit log now names this account {deletion.pseudonym}. ({counts})")
    _out("The worker removes builder tokens and repository access within a minute.")
    return 0


async def _retention(database: Database, dry_run: bool, names: list[str] | None) -> int:
    try:
        outcomes = await run_retention(
            database, dry_run=dry_run, names=names, raise_on_failure=False
        )
    except UnknownPolicyError as exc:
        _out(str(exc))
        return 2
    verb = "would remove" if dry_run else "removed"
    for o in outcomes:
        if o.error:
            _out(f"{o.policy:<28} FAILED ({o.error}); see the log")
        elif o.skipped:
            _out(f"{o.policy:<28} skipped: {o.skipped}")
        else:
            _out(f"{o.policy:<28} {verb} {o.removed}")
    return 1 if any(o.error for o in outcomes) else 0


def _policies() -> int:
    for policy in select_policies():
        when = "" if policy.scheduled else " (scheduled by its own job)"
        _out(f"{policy.name}{when}\n    {policy.description}")
    return 0


async def _run(args: argparse.Namespace) -> int:
    if args.command == "policies":
        return _policies()
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        if args.command == "retention":
            return await _retention(database, args.dry_run, args.policy)
        async with database.session() as db:
            if args.command == "export":
                return await _export(db, args.email, args.out)
            if args.command == "check":
                return await _check(db, args.email)
            return await _delete(db, args.email, args.yes)
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.privacy",
        description="Export or delete a member's personal data, and apply retention.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export", help="write a member's personal data as JSON")
    export.add_argument("--email", required=True, help="the address they sign in with")
    export.add_argument("--out", required=True, help="file to write, or - for stdout")
    check = sub.add_parser("check", help="can this account be deleted now?")
    check.add_argument("--email", required=True)
    delete = sub.add_parser("delete", help="delete a member's account and personal data")
    delete.add_argument("--email", required=True)
    delete.add_argument("--yes", action="store_true", help="really delete")
    retention = sub.add_parser("retention", help="apply the retention policies now")
    retention.add_argument("--dry-run", action="store_true", help="count, change nothing")
    retention.add_argument("--policy", action="append", help="only this policy (repeatable)")
    sub.add_parser("policies", help="list the retention policies and their periods")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except InvalidEmailError as exc:
        _out(str(exc))
        return 2
