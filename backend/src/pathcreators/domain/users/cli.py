"""Grant and revoke ``admin`` / ``event-manager``: the admin bootstrap.

Run it where the API runs, with the same database settings::

    # local (reads .secrets/database_url)
    cd backend
    uv run python -m pathcreators.domain.users grant --email you@example.org --role admin
    uv run python -m pathcreators.domain.users grant --email sam@example.org --role event-manager
    uv run python -m pathcreators.domain.users grant --email sam@example.org --role event-manager \\
        --event 1f0c…                      # only for one event
    uv run python -m pathcreators.domain.users revoke --email sam@example.org --role event-manager
    uv run python -m pathcreators.domain.users list

    # staging / production
    kubectl -n pathcreators-system exec deploy/api -- \\
        python -m pathcreators.domain.users grant --email you@example.org --role admin

If the person has never signed in, ``grant`` creates their account first; it becomes theirs
the first time they sign in with that address. Nobody can use it without the email.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.users.identity import InvalidEmailError, normalise_email
from pathcreators.domain.users.models import RoleGrant, User
from pathcreators.domain.users.roles import GRANTABLE_ROLES, Role
from pathcreators.domain.users.service import (
    RoleNotGrantableError,
    ensure_user_for_email,
    find_user_by_email,
    grant_role,
    revoke_role,
)

GRANTABLE = sorted(r.value for r in GRANTABLE_ROLES)


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


EVENT_FOREIGN_KEY = "fk_role_grants_event_id_events"


def _is_missing_event(exc: IntegrityError) -> bool:
    """Only a foreign-key violation on role_grants.event_id means "no such event"."""
    orig = exc.orig
    cause = getattr(orig, "__cause__", None)  # the asyncpg error, which names the constraint
    sqlstate = getattr(orig, "sqlstate", None) or getattr(cause, "sqlstate", None)
    constraint = getattr(cause, "constraint_name", None) or getattr(orig, "constraint_name", None)
    return sqlstate == "23503" and constraint == EVENT_FOREIGN_KEY


async def _grant(db: AsyncSession, email: str, role: Role, event_id: uuid.UUID | None) -> int:
    email = normalise_email(email)
    user, created = await ensure_user_for_email(db, email)
    try:
        granted = await grant_role(db, user.id, role, event_id=event_id)
    except IntegrityError as exc:
        await db.rollback()
        if _is_missing_event(exc):
            _out(f"There's no event with id {event_id}. Copy the id from the event's page.")
        else:
            _out("The database refused the grant, so nothing changed. Run the command again.")
        return 2
    if created:
        _out(f"Created an account for {email}. It is theirs when they first sign in.")
    if granted:
        scope = f"event {event_id}" if event_id else "every event"
        _out(f"Granted {role.value} to {email} ({scope}).")
    else:
        _out(f"{email} already has {role.value}. Nothing changed.")
    await db.commit()
    return 0


async def _revoke(db: AsyncSession, email: str, role: Role, event_id: uuid.UUID | None) -> int:
    email = normalise_email(email)
    user = await find_user_by_email(db, email)
    if user is None or not await revoke_role(db, user.id, role, event_id=event_id):
        _out(f"{email} does not have {role.value}. Nothing changed.")
        return 1
    await db.commit()
    _out(f"Removed {role.value} from {email}.")
    return 0


async def _list(db: AsyncSession) -> int:
    rows = await db.execute(
        select(User.email, RoleGrant.role, RoleGrant.event_id)
        .join(User, User.id == RoleGrant.user_id)
        .order_by(RoleGrant.role, User.email)
    )
    found = rows.all()
    if not found:
        _out("Nobody has a granted role yet.")
    for email, role, event_id in found:
        _out(f"{role:<14} {email}  ({f'event {event_id}' if event_id else 'every event'})")
    return 0


async def _run(args: argparse.Namespace) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        _out("database_url is not set. Run `just init-secrets`, or set PATHCREATORS_DATABASE_URL.")
        return 2
    try:
        async with database.session() as db:
            if args.command == "list":
                return await _list(db)
            role = Role(args.role)
            if args.command == "grant":
                return await _grant(db, args.email, role, args.event)
            return await _revoke(db, args.email, role, args.event)
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.domain.users",
        description="Grant or revoke the admin and event-manager roles.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("grant", "give someone a role"), ("revoke", "take a role away")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--email", required=True, help="the address they sign in with")
        cmd.add_argument("--role", required=True, choices=GRANTABLE)
        cmd.add_argument("--event", type=uuid.UUID, help="limit event-manager to one event id")
    sub.add_parser("list", help="show everyone with a granted role")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except (InvalidEmailError, RoleNotGrantableError) as exc:
        _out(str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
