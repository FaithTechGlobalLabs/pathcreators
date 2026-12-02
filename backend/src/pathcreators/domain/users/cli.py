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
    kubectl -n pathcreators-system exec deploy/pathcreators-api -- \\
        python -m pathcreators.domain.users grant --email you@example.org --role admin

If the person has never signed in, ``grant`` creates their account first; it becomes theirs
the first time they sign in with that address. Nobody can use it without the email.

Invite links (X-8): print links that let people set up an account with a password, or set a
new one. Each link works once; the URLs are printed only now (only a hash is stored)::

    uv run python -m pathcreators.domain.users invite --role participant --count 5
    uv run python -m pathcreators.domain.users invite --role participant --email maya@example.org
    uv run python -m pathcreators.domain.users invite --role event-manager \\
        --email sam@example.org --event 1f0c…   # manager of one event (omit: every event)
    uv run python -m pathcreators.domain.users invite --reset --email maya@example.org

    # staging / production
    kubectl -n pathcreators-system exec deploy/pathcreators-api -- \\
        python -m pathcreators.domain.users invite --role participant --count 5
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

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
from pathcreators.gateway.access import revocations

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


TAINTED = {
    "invite": (
        "{email} has an unverified account created through an invite link, so a role granted "
        "now could go to whoever set its password. Ask the person to sign in with an email link "
        "or code first, then grant again. Or run grant with --reclaim to remove its password and "
        "end its sessions, Creator tokens and device approvals before granting (on the People "
        'page: "Remove password and give role").'
    ),
    "manager_reset": (
        "{email}'s password was set through an organiser's reset link, so a role granted now "
        "could go to whoever used that link. Signing in by email won't change that. Run grant "
        "with --reclaim to remove its password and end its sessions, Creator tokens and device "
        'approvals before granting (on the People page: "Remove password and give role").'
    ),
}


async def _grant(
    db: AsyncSession,
    email: str,
    role: Role,
    event_id: uuid.UUID | None,
    *,
    reclaim: bool = False,
) -> int:
    # Imported here: the role commands work without the invite feature's dependencies loaded.
    from pathcreators.security.invites.reclaim import grant_taint, wipe_before_grant

    email = normalise_email(email)
    # The account first (made if need be), then the check under its lock, held until the
    # commit, so nobody signs in with the invite's password between the check and the grant.
    user, created = await ensure_user_for_email(db, email)
    taint = await grant_taint(db, email)
    if taint is not None:
        if not reclaim:
            await db.rollback()
            _out(TAINTED[taint.value].format(email=email))
            return 2
        await wipe_before_grant(db, email)
        _out(
            f"Removed the invite password of {email} and ended its sessions, Creator tokens and "
            "device approvals. Only an email sign-in opens it now."
        )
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
    await revocations.announce(db)  # a wipe's revoked tokens: every replica drops them now
    return 0


async def _revoke(db: AsyncSession, email: str, role: Role, event_id: uuid.UUID | None) -> int:
    from pathcreators.domain.users.people import PeopleError, refuse_last_admin

    email = normalise_email(email)
    user = await find_user_by_email(db, email)
    if user is not None and role is Role.ADMIN:
        try:
            await refuse_last_admin(db, user.id)  # the same lock and rule as the People page
        except PeopleError as error:
            await db.rollback()
            _out(error.message)
            return 2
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


def _when(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


async def _invite(db: AsyncSession, args: argparse.Namespace) -> int:
    # Imported here: the grant/list commands must not need the sign-in settings.
    from pathcreators.security.auth.config import AuthConfigError, resolve_auth_config
    from pathcreators.security.auth.settings import AuthSettings
    from pathcreators.security.invites.service import (
        InviteError,
        make_reset_link,
        make_setup_links,
    )
    from pathcreators.settings import Settings, get_settings

    try:
        config = resolve_auth_config(get_settings(Settings), get_settings(AuthSettings))
    except AuthConfigError as exc:
        _out(f"The sign-in settings aren't complete here, so no link was made: {exc}")
        return 2
    try:
        if args.reset:
            if not args.email:
                _out("A reset link needs --email: the address the person signs in with.")
                return 2
            reset = await make_reset_link(
                db,
                key=config.magic_link_key,
                base_url=config.public_base_url,
                email=args.email,
                created_by=None,
            )
            await db.commit()
            _out(
                f"Reset link for {reset.link.email}. It works once, until "
                f"{_when(reset.link.expires_at)}, and signs them out everywhere else."
            )
            _out("It is shown only now. Send it to them privately:")
            _out(reset.url)
            return 0
        made = await make_setup_links(
            db,
            key=config.magic_link_key,
            base_url=config.public_base_url,
            role=args.role,
            event_id=args.event,
            email=args.email,
            days=args.days,
            count=args.count,
            created_by=None,
        )
    except InviteError as exc:
        await db.rollback()
        _out(exc.message)
        return 2
    await db.commit()
    first = made[0].link
    # The console's words (#45): a participant link for no event isn't "for every event".
    scope = (
        f"event {first.event_id}"
        if first.event_id
        else ("every event" if first.role == "event-manager" else "no particular event")
    )
    who = f"only for {first.email}" if first.email else "for whoever opens it"
    noun = "link" if len(made) == 1 else "links"
    _out(
        f"{len(made)} setup {noun} ({first.role}, {scope}), each {who}, working once until "
        f"{_when(first.expires_at)}."
    )
    _out(f"They are shown only now. Send each person their own {noun.rstrip('s')}:")
    for item in made:
        _out(item.url)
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
            if args.command == "invite":
                return await _invite(db, args)
            role = Role(args.role)
            if args.command == "grant":
                return await _grant(db, args.email, role, args.event, reclaim=args.reclaim)
            return await _revoke(db, args.email, role, args.event)
    finally:
        await database.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pathcreators.domain.users",
        description="Grant or revoke the admin and event-manager roles, and make invite links.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("grant", "give someone a role"), ("revoke", "take a role away")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--email", required=True, help="the address they sign in with")
        cmd.add_argument("--role", required=True, choices=GRANTABLE)
        cmd.add_argument("--event", type=uuid.UUID, help="limit event-manager to one event id")
        if name == "grant":
            cmd.add_argument(
                "--reclaim",
                action="store_true",
                help="if an invite link set up this account and nobody has proved the address "
                "by email yet: remove its password and end its sessions, tokens and device "
                "approvals before granting",
            )
    sub.add_parser("list", help="show everyone with a granted role")
    invite = sub.add_parser(
        "invite",
        help="print invite links: set up an account with a password, or (--reset) a new one",
    )
    invite.add_argument(
        "--role",
        default="participant",
        choices=["participant", "event-manager"],
        help="what a setup link grants (never admin; default participant)",
    )
    invite.add_argument("--event", type=uuid.UUID, help="the event the link is for")
    invite.add_argument("--email", help="lock the link to this address")
    invite.add_argument("--days", type=int, default=7, help="how long it works (1-30, default 7)")
    invite.add_argument("--count", type=int, default=1, help="how many links (1-50, default 1)")
    invite.add_argument(
        "--reset",
        action="store_true",
        help="a password reset link for the account of --email (works for 24 hours)",
    )
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except (InvalidEmailError, RoleNotGrantableError) as exc:
        _out(str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
