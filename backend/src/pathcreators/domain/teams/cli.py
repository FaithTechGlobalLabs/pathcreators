"""``python -m pathcreators.domain.teams``: take someone off a team from the terminal.

    python -m pathcreators.domain.teams remove-member \\
        --team <team-id> --user <their email> --as <your email> --reason "<why, a sentence>"

The operator path for an event manager's removal (E14.S6 R-15) until the console has a button
for it. It runs exactly what ``POST /api/teams/{id}/members/{uid}/manager-removal`` runs, as the
person named by ``--as``, who must be an event manager of the team's event (or an admin): the
removal is audited under their name, with the reason. Then it delivers the outbox, so the
person's builder tokens are revoked and their repository access and the deploy credential
are taken back before the command returns (the worker would do it within seconds anyway).

The team leader can't be removed this way (hand leadership over first, or reject or withdraw
the team). Like every operator command it needs ``database_url`` (``.secrets/``).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from pathcreators import outbox
from pathcreators.db.session import Database
from pathcreators.db.settings import DatabaseSettings
from pathcreators.domain.teams.manager_removal import remove_member_as_manager
from pathcreators.domain.teams.service import TeamError
from pathcreators.domain.users.service import find_user_by_email, grants_of
from pathcreators.security.auth.roles import Principal


async def remove_member(team_id: uuid.UUID, email: str, acting_as: str, reason: str) -> int:
    database = Database.from_settings(DatabaseSettings())
    if database is None:
        sys.stdout.write("database_url is not set. Run `just init-secrets`.\n")
        return 2
    try:
        async with database.session() as db:
            manager = await find_user_by_email(db, acting_as)
            target = await find_user_by_email(db, email)
            if manager is None or manager.disabled_at is not None:
                sys.stdout.write("No working account with the --as email address.\n")
                return 1
            if target is None:
                sys.stdout.write("No account with the --user email address.\n")
                return 1
            principal = Principal(
                user_id=manager.id,
                email=manager.email,
                display_name=manager.display_name,
                session_id=uuid.uuid4(),  # no web session: the terminal
                issuer="cli",
                grants=tuple(await grants_of(db, manager.id)),
            )
            try:
                was_builder = await remove_member_as_manager(
                    db,
                    team_id,
                    target_user_id=target.id,
                    principal=principal,
                    reason=reason,
                    now=datetime.now(UTC),
                )
            except TeamError as problem:
                sys.stdout.write(f"Not removed ({problem.code}): {problem.message}\n")
                return 1
            await db.commit()
        report = await outbox.drain(database)
    finally:
        await database.dispose()
    sys.stdout.write(
        f"Removed {email} from the team{' (a builder)' if was_builder else ''}. "
        f"Delivered {report.dispatched} outbox event(s): their tokens are revoked and their "
        "repository access is being taken back.\n"
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pathcreators.domain.teams")
    sub = parser.add_subparsers(dest="command", required=True)
    remove = sub.add_parser(
        "remove-member", help="take someone off a team at any time (as an event manager)"
    )
    remove.add_argument("--team", required=True, type=uuid.UUID, help="team id")
    remove.add_argument("--user", required=True, help="email of the person to remove")
    remove.add_argument(
        "--as", dest="acting_as", required=True, help="your email (an event manager or admin)"
    )
    remove.add_argument("--reason", required=True, help="why, in a sentence (audit log)")
    args = parser.parse_args(argv)
    return asyncio.run(remove_member(args.team, args.user, args.acting_as, args.reason))
