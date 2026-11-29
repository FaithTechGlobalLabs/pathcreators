"""Brings your team's database up to date by running the files in migrations/, in order.

You don't usually run this yourself: every deploy runs it before the new version of your app
starts, and so does `docker compose up` on your laptop. To run it by hand:

    python -m app.migrate

How it works, in plain words:

* Each change to the database (a new table, a new column) is one SQL file in migrations/, named
  with a number and what it does: 001_create_visits.sql, 002_add_visit_page.sql, ...
* The files run in number order. Each one runs once: the table schema_migrations remembers
  which have run (and a fingerprint of each, so an edited file is noticed).
* Each file runs in its own transaction: if anything in it fails, none of it is kept, and the
  deploy stops with the error. Your previous version stays live.
* An older version of the app may start after a newer one has run more files (a restart, or a
  `git revert`): files numbered after the newest one it knows about are fine, it carries on.
* If the database can't be reached at all, nothing can be checked: the app starts anyway (it
  shows "database unavailable" until the database is back) and this says so loudly. A deploy
  shows that as a warning. Push again once the database is back, so pending files run.

Settings (environment variables, all optional):

    MIGRATE_WAIT_SECONDS       how long to keep trying to connect (default 20)
    MIGRATE_STATEMENT_TIMEOUT  the longest one statement may run (default 2min)
    MIGRATE_LOCK_TIMEOUT       the longest to wait for another deploy's migrations, or for a
                               busy table (default 1min)

Never edit or rename a file that has already run on the internet: add a new file instead.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.db import connect

log = logging.getLogger("migrate")

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
NAME = re.compile(r"^(\d{3,})_[a-z0-9_]+\.sql$")
# Any number works, as long as every copy of this app uses the same one: it makes two deploys
# that start at the same moment take turns instead of running the same file twice.
LOCK_ID = 7_301_955
TABLE = "schema_migrations"
DURATION = re.compile(r"^\d+(ms|s|min)$")

# What a Postgres error code means for a beginner, and what to do about it.
HINTS = {
    "42501": (
        "Your team's database user may create and change tables, indexes, views and functions"
        " in the 'public' schema. It can't create databases, schemas, roles or extensions, or"
        " change the database's settings. Do it with tables in 'public' instead."
    ),
    "25006": (
        "Your database is over its size limit, so it is read-only. Delete data you don't need"
        " (or ask your event manager for a cleanup window), then deploy again."
    ),
    "42P07": "That table or index already exists. Use CREATE TABLE IF NOT EXISTS, or a new name.",
    "42701": "That column already exists. Use ADD COLUMN IF NOT EXISTS, or a new name.",
    "42P01": "That table doesn't exist (yet). Check the name, and that an earlier file creates it.",
    "42601": "There is a typo in the SQL. Look near the place the error mentions.",
    "57014": (
        "One statement ran longer than the limit (MIGRATE_STATEMENT_TIMEOUT, 2 minutes unless"
        " changed). Make it do less: for a big change to existing rows, split it over several"
        " files, or ask your event manager."
    ),
    "55P03": (
        "A table it needed was busy for too long (MIGRATE_LOCK_TIMEOUT). This usually passes:"
        " run the deploy again (Actions, Run workflow)."
    ),
    "25001": (
        "That command can't run in a migration. CREATE DATABASE: you already have your own"
        " database, so create tables in it instead. CREATE INDEX CONCURRENTLY: leave out"
        " CONCURRENTLY (your tables are small enough). VACUUM: not needed."
    ),
}
# Every file already runs in its own transaction; a statement like these would end it early.
TRANSACTION_WORDS = {"BEGIN", "START", "COMMIT", "END", "ROLLBACK", "ABORT"}
_HIDDEN = re.compile(
    r"--[^\n]*"  # comments
    r"|/\*.*?\*/"
    r"|'(?:[^']|'')*'"  # 'strings'
    r'|"(?:[^"]|"")*"'  # "identifiers"
    r"|\$([A-Za-z_][A-Za-z0-9_]*|)\$.*?\$\1\$",  # $$ function bodies $$
    re.DOTALL,
)


def transaction_control(sql: str) -> str | None:
    """The first statement in ``sql`` that starts, ends or aborts a transaction, if any. Text in
    comments, quotes and $$ function bodies doesn't count; neither does ROLLBACK TO a
    savepoint, or the END of a BEGIN ATOMIC function body."""
    atomic = False
    for statement in _HIDDEN.sub(" ", sql).split(";"):
        words = statement.split()
        if not words:
            continue
        first = words[0].upper()
        if re.search(r"\bBEGIN\s+ATOMIC\b", statement, re.IGNORECASE):
            atomic = True
            continue
        if atomic:
            atomic = first != "END"
            continue
        if first == "ROLLBACK" and len(words) > 1 and words[1].upper() in ("TO", "PREPARED"):
            continue
        if first in TRANSACTION_WORDS:
            return " ".join(words[:3])
    return None


class MigrationError(RuntimeError):
    """Something a person has to fix. The message says what, in plain words."""


@dataclass(frozen=True)
class Migration:
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def load(folder: Path = MIGRATIONS) -> list[Migration]:
    """The migration files, in the order they run. Refuses names it can't put in order."""
    if not folder.is_dir():
        return []
    found: list[Migration] = []
    numbers: dict[int, str] = {}
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path.name.lower() == "readme.md":
            continue
        match = NAME.match(path.name)
        if not match:
            raise MigrationError(
                f"migrations/{path.name}: name it like 003_add_notes.sql (a number, an"
                " underscore, lower-case words joined by underscores, then .sql)."
            )
        number = int(match.group(1))
        if number in numbers:
            raise MigrationError(
                f"migrations/{path.name} and migrations/{numbers[number]} have the same"
                f" number ({number}). Give the newer one the next free number."
            )
        numbers[number] = path.name
        sql = path.read_text(encoding="utf-8")
        found_control = transaction_control(sql)
        if found_control:
            raise MigrationError(
                f"migrations/{path.name}: leave out {found_control!r} (and BEGIN, COMMIT, END,"
                " ROLLBACK, ABORT). Every file already runs in its own transaction."
            )
        found.append(Migration(path.name, sql))
    return sorted(found, key=lambda m: int(NAME.match(m.name).group(1)))  # type: ignore[union-attr]


def number(name: str) -> int | None:
    match = NAME.match(name)
    return int(match.group(1)) if match else None


def pending(migrations: list[Migration], applied: dict[str, str]) -> list[Migration]:
    """The files that haven't run yet, in order.

    Refuses when a file that ran was changed, when one that ran is missing although this
    version has files numbered after it, and when a file that hasn't run is numbered before one
    that has (it would run out of order). Files that ran and are numbered after this version's
    newest file come from a newer version of the app: that is fine (an older pod restarting, or
    a `git revert`)."""
    known = {m.name: m for m in migrations}
    highest = max((number(m.name) or 0 for m in migrations), default=0)
    newer: list[str] = []
    for name, checksum in sorted(applied.items()):
        if name in known:
            if known[name].checksum != checksum:
                raise MigrationError(
                    f"migrations/{name} was changed after it ran on this database. Change it"
                    " back, and put the change in a new file instead. (On your laptop you can"
                    " start again from an empty database: docker compose down -v)"
                )
            continue
        ran_number = number(name)
        if ran_number is not None and ran_number > highest:
            newer.append(name)
            continue
        raise MigrationError(
            f"migrations/{name} has already run on this database, but the file is gone. Put it"
            " back exactly as it was: it won't run again. (If you reverted the change that"
            " added it, its change is still in the database: restore just that file, and to"
            " undo what it did, add a new file.)"
        )
    if newer:
        log.info(
            "A newer version of the app ran migrations %s on this database; continuing"
            " (this version doesn't need them).",
            ", ".join(newer),
        )
    todo = [m for m in migrations if m.name not in applied]
    latest = max(applied, key=lambda n: number(n) or 0, default=None)
    for migration in todo:
        if latest is not None and (number(migration.name) or 0) < (number(latest) or 0):
            raise MigrationError(
                f"migrations/{migration.name} hasn't run yet, but {latest}, which comes after"
                f" it, already has. Give it a number after {number(latest)} (rename the file)."
            )
    return todo


def on_laptop() -> bool:
    """True for the database docker compose starts on a laptop (it needs no encryption), False
    for the team's database on the internet."""
    return "sslmode=disable" in os.environ.get("DATABASE_URL", "")


ADD_COLUMN_NOT_NULL = re.compile(r"\bADD\s+(?:COLUMN\s+)?[^;]*\bNOT\s+NULL\b", re.I)
SET_NOT_NULL = re.compile(r"\bSET\s+NOT\s+NULL\b", re.I)


def not_null_hint(message: str, sql: str) -> str:
    """Error 23502 (a NOT NULL column without a value), by what the migration did."""
    if "violates not-null constraint" in message:
        return (
            "A row is being saved without a value for a NOT NULL column. Give that column a"
            " value in the INSERT or UPDATE, or give the column a DEFAULT."
        )
    where = (
        "This table already has rows on your laptop's database."
        if on_laptop()
        else "This table already has rows on your team's database. On your laptop it may have"
        " been empty, which is why it worked there."
    )
    if SET_NOT_NULL.search(sql) and not ADD_COLUMN_NOT_NULL.search(sql):
        fix = (
            "Fill in the empty values first, in the same file (UPDATE ... SET <column> = ..."
            " WHERE <column> IS NULL), then SET NOT NULL."
        )
    else:
        fix = (
            "Give the new column a starting value (ADD COLUMN ... NOT NULL DEFAULT ...), or"
            " leave out NOT NULL."
        )
    return f"{where} {fix} Nothing in this file ran, so fix it (don't add a new one)."


def explain(exc: BaseException, sql: str = "") -> str:
    """A database error in plain words, with a hint for the common ones. ``sql`` is the
    migration that caused it, when there is one: some hints depend on what it did."""
    details: dict[str, Any] = {}
    if exc.args and isinstance(exc.args[0], dict):
        details = exc.args[0]
    message = details.get("M") or str(exc)
    code = details.get("C", "")
    hint = not_null_hint(message, sql) if code == "23502" else HINTS.get(code, "")
    return f"{message} (error {code})" + (f"\n  What to do: {hint}" if hint else "")


class DatabaseUnreachable(RuntimeError):
    """The database didn't answer, so nothing could be checked."""


def _connect_with_retries(wait_seconds: float) -> Any:
    """The database may still be starting (on your laptop) or busy: try for a while."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            return connect()
        except Exception as exc:  # the driver raises several kinds; all mean "not yet"
            if time.monotonic() >= deadline:
                raise DatabaseUnreachable(explain(exc)) from None
            time.sleep(2)


def _duration(name: str, default: str) -> str:
    value = os.environ.get(name, default)
    if not DURATION.match(value):
        raise MigrationError(f"{name} must look like 90s, 2min or 500ms, not {value!r}.")
    return value


def _applied(con: Any) -> dict[str, str]:
    exists = con.run(f"SELECT to_regclass('public.{TABLE}') IS NOT NULL")[0][0]
    if not exists:
        return {}
    return dict(con.run(f"SELECT name, checksum FROM {TABLE}"))


def migrate(
    *,
    folder: Path = MIGRATIONS,
    wait_seconds: float = 20,
    statement_timeout: str = "2min",
    lock_timeout: str = "1min",
) -> list[str]:
    """Run every pending migration. Returns the names of the files it ran. Raises
    ``DatabaseUnreachable`` when it couldn't connect, ``MigrationError`` for anything to fix."""
    migrations = load(folder)
    con = _connect_with_retries(wait_seconds)
    try:
        # Your team's database stops any statement after 30 seconds; migrations get longer.
        con.run(f"SET statement_timeout = '{statement_timeout}'")
        con.run(f"SET lock_timeout = '{lock_timeout}'")
        return _run(con, migrations, lock_timeout)
    except MigrationError:
        raise
    except Exception as exc:  # anything the database said outside a migration file
        raise MigrationError(f"The database refused: {explain(exc)}") from None
    finally:
        try:
            con.close()  # also releases the lock
        except Exception:  # noqa: S110 - already closed by the server; nothing to release
            pass


def _run(con: Any, migrations: list[Migration], lock_timeout: str) -> list[str]:
    try:
        con.run("SELECT pg_advisory_lock(:id)", id=LOCK_ID)
    except Exception as exc:
        if "55P03" in explain(exc):
            raise MigrationError(
                f"Another copy of the app has been running migrations for over {lock_timeout},"
                " so this one stopped waiting. Wait for that deploy to finish, then run the"
                " deploy again (Actions, Run workflow)."
            ) from None
        raise
    todo = pending(migrations, _applied(con))
    if not todo:
        log.info("The database is up to date (%d migrations).", len(migrations))
        return []
    con.run(
        f"CREATE TABLE IF NOT EXISTS {TABLE} ("
        " name text PRIMARY KEY,"
        " checksum text NOT NULL,"
        " applied_at timestamptz NOT NULL DEFAULT now())"
    )
    ran: list[str] = []
    for migration in todo:
        log.info("Running migrations/%s", migration.name)
        con.run("BEGIN")
        try:
            con.run(migration.sql)
            con.run(
                f"INSERT INTO {TABLE} (name, checksum) VALUES (:name, :checksum)",
                name=migration.name,
                checksum=migration.checksum,
            )
            con.run("COMMIT")
        except Exception as exc:
            reason = explain(exc, migration.sql)
            try:
                con.run("ROLLBACK")
            except Exception:  # noqa: S110 - the connection is gone: nothing was kept anyway
                pass
            raise MigrationError(
                f"migrations/{migration.name} failed, so nothing in it was kept:\n  {reason}"
            ) from None
        ran.append(migration.name)
    log.info("Done: ran %d migration(s).", len(ran))
    return ran


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if not os.environ.get("DATABASE_URL"):
        log.info("No DATABASE_URL, so there is no database to update. Nothing to do.")
        return 0
    try:
        migrate(
            wait_seconds=float(os.environ.get("MIGRATE_WAIT_SECONDS", "20")),
            statement_timeout=_duration("MIGRATE_STATEMENT_TIMEOUT", "2min"),
            lock_timeout=_duration("MIGRATE_LOCK_TIMEOUT", "1min"),
        )
    except DatabaseUnreachable as reason:
        # Without the database nothing can be checked. Starting anyway keeps the app up (it
        # shows "database unavailable") instead of down; deploy.sh turns this into a warning.
        log.warning(
            "MIGRATIONS NOT CHECKED: couldn't reach the database (%s). Starting the app"
            " anyway. If this deploy added files to migrations/, they have NOT run: push again"
            " (or Actions, Run workflow) once the database is back.",
            reason,
        )
        return 0
    except MigrationError as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
