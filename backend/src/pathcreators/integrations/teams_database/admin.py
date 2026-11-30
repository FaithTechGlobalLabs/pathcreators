"""Admin operations on the shared teams database server (DATA-01, DATA-03; ADR-005).

Promoted from spike E02.S3 (``cluster/team/provision-db.sql``, ``db-size-check.sh``,
``db-maintenance.sh``):

* **One role and one database per team**, both named by ``orchestrator.state.names``. The
  role is a plain login role with a connection limit and timeouts. **The platform admin owns
  the database**: the team role gets ``CONNECT`` and ``TEMPORARY`` on it and ``USAGE, CREATE``
  on schema ``public``, so it owns only what it creates and can't ``ALTER DATABASE`` (for
  instance to lift the read-only switch). ``CONNECT`` is revoked from ``PUBLIC``.
* **Size limit** (Postgres has no per-database quota), applied by ``enforce_size``:

  ======================  ============================================================
  80 % of the limit       flagged (``near_limit``)
  100 %                   read-only, open sessions ended: writes fail with "cannot
                          execute INSERT in a read-only transaction", reads work
  120 %                   the role's connection limit drops to 0 (also as soon as a
                          read-only database grows: someone is writing past the lock)
  back under 80 %         unlocked (only then: no flapping around 100 %)
  ======================  ============================================================

  **Read-only is enforced with ownership and privileges, not only a setting** (F-08, threat
  model). ``default_transaction_read_only`` on the database gives the clear error, but any
  session can switch it off, and an owner can always write to its own tables (or grant
  itself the right back). So the lock also hands every object the team owns in its database
  to the team's **lock role** (``lock_role``: no login, a member of nothing), grants the team
  ``SELECT`` on its tables and views, and takes away ``CREATE`` on schema ``public``,
  ``TEMPORARY`` on the database and ``EXECUTE`` on its routines (a ``SECURITY DEFINER``
  function would run as the new owner). It also takes back every grant the team made
  before the lock, to ``PUBLIC`` or to itself, on tables, sequences, columns and large
  objects (R-02): ``REASSIGN`` keeps them. Unlocking hands everything back, and gives back
  only the ``EXECUTE`` rights the lock took (saved in schema ``pathcreators_lock``, which only
  the admin can read and which goes with the unlock). While the lock lands, the role's
  connection limit is 0: a team reconnecting in a loop can't open a session between the
  end of its old ones and the change of owner, and hold a lock on a table until the change
  gives up (F-08). If the change gives up anyway (a lock held elsewhere), the state is still
  recorded and the next check ends the team's sessions and tries again. The role's
  timeouts are defaults any session can change, not a control. What remains is large
  objects (any role may create one once it switches read-only off), which
  the next check stops (no connections) as soon as the database grows while read-only.
  Sessions get a ``temp_file_limit`` (when the admin may set it), so a spilling query can't
  fill the shared disk either. The size job checks databases near their limit more often
  (``teams_database_size_check_near_interval_seconds``).

* **Recovery without raising the limit**: a cleanup window unlocks the database and the size
  job leaves it alone; ``compact`` runs ``VACUUM FULL`` *as the team role* (deleted rows don't
  shrink a database by themselves); ending the window re-checks the size.

Every statement is idempotent, so provisioning converges however often it runs. Identifiers
are checked against a strict pattern and quoted. The password never reaches the server: the
role gets a SCRAM-SHA-256 verifier computed here. The admin is **not a superuser** (like
DigitalOcean's ``doadmin``): it needs only ``CREATEROLE`` and ``CREATEDB``. Connections
verify the server certificate when the admin URL says ``sslmode=verify-full`` (the default
everywhere but unit tests).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg
import structlog

log = structlog.get_logger(__name__)

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_TIMEOUT = re.compile(r"^\d+(ms|s|min)$")
_SIZE = re.compile(r"^(-1|\d+(kB|MB|GB|TB))$")
LOCK_SCHEMA = "pathcreators_lock"
"""Where a lock saves what it takes away from the team's routines, inside the team's database
(owned by the admin, nothing granted on it); dropped when the database unlocks."""
GROWTH_SLACK_BYTES = 2 * 1024 * 1024
"""How much a locked database may still grow between checks (statistics, a vacuum's
bookkeeping) before the growth counts as a team writing past its lock."""


class SizeState(StrEnum):
    OK = "ok"
    NEAR_LIMIT = "near_limit"
    READ_ONLY = "read_only"
    STOPPED = "stopped"
    CLEANUP = "cleanup"


NEAR = 0.8
LOCK = 1.0
STOP = 1.2


def ident(name: str) -> str:
    """``name`` double-quoted, after checking it is a plain lower-case identifier."""
    if not _IDENT.match(name):
        raise ValueError(f"{name!r} is not a valid team database identifier")
    return f'"{name}"'


def decide_size_state(
    size_bytes: int, limit_mb: int, previous: SizeState | None, *, cleanup_open: bool
) -> SizeState:
    """The state the database should be in (pure; see the table in the module docstring)."""
    if cleanup_open:
        return SizeState.CLEANUP
    ratio = size_bytes / (limit_mb * 1024 * 1024)
    if ratio >= STOP:
        return SizeState.STOPPED
    if ratio >= LOCK:
        # Already stopped stays stopped until it is under 80 % (or a cleanup window opens).
        return SizeState.STOPPED if previous is SizeState.STOPPED else SizeState.READ_ONLY
    if ratio >= NEAR:
        if previous in (SizeState.READ_ONLY, SizeState.STOPPED):
            return previous
        return SizeState.NEAR_LIMIT
    return SizeState.OK


@dataclass(frozen=True)
class RoleSettings:
    connection_limit: int = 3
    statement_timeout: str = "30s"
    idle_in_transaction_timeout: str = "60s"
    temp_file_limit: str = "1GB"
    """Temporary files one session may use (sorts and hashes that spill to disk count against
    the shared server's disk, not the team's database size). ``-1``: no limit."""

    def __post_init__(self) -> None:
        if self.connection_limit < 1:
            raise ValueError("connection_limit must be at least 1")
        for value in (self.statement_timeout, self.idle_in_transaction_timeout):
            if not _TIMEOUT.match(value):
                raise ValueError(f"timeout {value!r} must look like 30s, 500ms or 1min")
        if not _SIZE.match(self.temp_file_limit):
            raise ValueError(f"temp_file_limit {self.temp_file_limit!r} must look like 1GB")


def _plain_dsn(url: str) -> str:
    """SQLAlchemy-style URLs (``postgresql+asyncpg://``) to what asyncpg accepts."""
    parts = urlsplit(url)
    scheme = parts.scheme.split("+", 1)[0]
    if scheme not in ("postgresql", "postgres"):
        raise ValueError("the teams database admin URL must start with postgresql://")
    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def _with_database(url: str, database: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database}", parts.query, parts.fragment))


def _ssl_from_query(url: str) -> tuple[str, ssl.SSLContext | str | None]:
    """asyncpg understands ``sslmode`` but verifies the hostname only with an explicit
    context; build one for ``verify-full`` so the check never silently degrades."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    mode = query.pop("sslmode", None)
    root = query.pop("sslrootcert", None)
    rest = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    if mode in ("verify-full", "verify-ca"):
        context = ssl.create_default_context(cafile=root)
        context.check_hostname = mode == "verify-full"
        return rest, context
    return rest, mode


def scram_sha256_verifier(
    password: str, *, salt: bytes | None = None, iterations: int = 4096
) -> str:
    """The SCRAM-SHA-256 secret Postgres stores for ``password`` (RFC 5802/7677), in the
    ``SCRAM-SHA-256$<iterations>:<salt>$<StoredKey>:<ServerKey>`` form ``ALTER ROLE ...
    PASSWORD`` accepts as-is. Passwords here are generated ASCII, so SASLprep is the
    identity."""
    if not password.isascii():
        raise ValueError("team database passwords are ASCII")
    salt = salt if salt is not None else os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def b64(raw: bytes) -> str:
        return base64.b64encode(raw).decode()

    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def lock_role(role: str) -> str:
    """The no-login role that owns the team's objects while its database is locked: the
    team role's name, cut to fit with a hash of the full name (always a valid identifier)."""
    ident(role)
    digest = hashlib.sha256(role.encode()).hexdigest()[:8]
    return f"{role[:50]}_lk_{digest}"


class TeamsDatabaseAdmin:
    lock_timeout = "10s"
    """How long locking or unlocking waits for a table another session holds."""

    def __init__(self, admin_url: str, *, role_settings: RoleSettings | None = None) -> None:
        self._url = _plain_dsn(admin_url)
        self.role_settings = role_settings or RoleSettings()
        self._temp_limit_warned = False

    @asynccontextmanager
    async def connect(self, database: str | None = None) -> AsyncIterator[asyncpg.Connection]:
        url = _with_database(self._url, database) if database else self._url
        dsn, ssl_arg = _ssl_from_query(url)
        conn = await asyncpg.connect(dsn, ssl=ssl_arg, timeout=15)
        try:
            yield conn
        finally:
            await conn.close()

    async def prepare_server(self, maintenance_databases: list[str]) -> list[str]:
        """Once per server: no one but the admin may connect to the maintenance databases.

        The admin is not a superuser (DigitalOcean's ``doadmin`` isn't), so it can only
        revoke on databases it owns (``defaultdb``); the server's own ``postgres`` and
        ``template1`` are locked down by the provider (or, locally, the stand-in's init
        script). Returns the databases it could not secure, which are logged."""
        async with self.connect() as conn:
            rows = await conn.fetch(
                "SELECT datname, pg_has_role(current_user, datdba, 'USAGE') AS mine"
                " FROM pg_database WHERE datname = ANY($1::text[])",
                maintenance_databases,
            )
            skipped = []
            for row in rows:
                if row["mine"]:
                    await conn.execute(
                        f"REVOKE CONNECT ON DATABASE {ident(row['datname'])} FROM PUBLIC"
                    )
                else:
                    skipped.append(row["datname"])
        if skipped:
            log.info("teams_db.not_owner", databases=skipped)
        return skipped

    def role_statement(self, role: str, password: str, connection_limit: int) -> str:
        """``ALTER ROLE`` for the team role, carrying a SCRAM-SHA-256 verifier worked out
        here, so the password itself never reaches the server (or its statement log)."""
        verifier = scram_sha256_verifier(password)
        # No SUPERUSER/REPLICATION/BYPASSRLS clauses: a non-superuser admin may not name them
        # at all, and a new role has none of them.
        return (
            f"ALTER ROLE {ident(role)} WITH LOGIN NOCREATEDB NOCREATEROLE"
            f" CONNECTION LIMIT {int(connection_limit)} PASSWORD '{verifier}'"
        )

    async def provision(
        self, *, database: str, role: str, password: str, stopped: bool = False
    ) -> None:
        """Create or converge the team's role and database (idempotent). ``stopped`` keeps
        the role's connection limit at 0 while the size job has stopped it."""
        db, rl = ident(database), ident(role)
        rs = self.role_settings
        async with self.connect() as conn:
            exists = await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role)
            if not exists:
                await conn.execute(f"CREATE ROLE {rl} LOGIN")
            # The admin acts as the role for compaction and may end its sessions: in
            # Postgres 16 a non-superuser creator needs this membership explicitly.
            await conn.execute(f"GRANT {rl} TO CURRENT_USER WITH INHERIT TRUE, SET TRUE")
            limit = 0 if stopped else rs.connection_limit
            await conn.execute(self.role_statement(role, password, limit))
            await self._apply_role_settings(conn, role)
            await self._ensure_lock_role(conn, role)
            if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", database):
                await conn.execute(f"CREATE DATABASE {db}")
            await conn.execute(f"REVOKE ALL ON DATABASE {db} FROM PUBLIC")
            await conn.execute(f"GRANT CONNECT, TEMPORARY ON DATABASE {db} TO {rl}")
        async with self.connect(database) as conn:
            await conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            await conn.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {rl}")
        log.info("teams_db.provisioned", database=database)

    async def drop(self, *, database: str, role: str) -> None:
        """Remove the team's database and role (idempotent): a team withdrawn or rejected
        before the event, and test clean-up. Post-event close is E13."""
        async with self.connect() as conn:
            await conn.execute(f"DROP DATABASE IF EXISTS {ident(database)} WITH (FORCE)")
            await conn.execute(f"DROP ROLE IF EXISTS {ident(role)}")
            await conn.execute(f"DROP ROLE IF EXISTS {ident(lock_role(role))}")

    async def _apply_role_settings(self, conn: asyncpg.Connection, role: str) -> None:
        """The role's defaults. The timeouts are defaults a session may change, not a
        control; ``temp_file_limit`` is a control (only a superuser, or a role granted
        ``SET`` on it, may change it), when the admin may set it."""
        rl, rs = ident(role), self.role_settings
        await conn.execute(f"ALTER ROLE {rl} SET statement_timeout = '{rs.statement_timeout}'")
        await conn.execute(
            f"ALTER ROLE {rl} SET idle_in_transaction_session_timeout = "
            f"'{rs.idle_in_transaction_timeout}'"
        )
        try:
            await conn.execute(f"ALTER ROLE {rl} SET temp_file_limit = '{rs.temp_file_limit}'")
        except asyncpg.InsufficientPrivilegeError:
            # A non-superuser admin needs GRANT SET ON PARAMETER temp_file_limit (PG 15+), or
            # the limit is set for the whole server (DigitalOcean's config): go-live.
            if not self._temp_limit_warned:
                self._temp_limit_warned = True
                log.warning("teams_db.temp_file_limit_not_set", reason="no SET privilege")

    async def _ensure_lock_role(self, conn: asyncpg.Connection, role: str) -> None:
        """The team's lock role exists, logs in nowhere, and the admin acts for it (needed to
        hand objects to it and back, and to compact a locked database)."""
        lk = lock_role(role)
        if not await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", lk):
            await conn.execute(f"CREATE ROLE {ident(lk)} NOLOGIN")
        await conn.execute(f"GRANT {ident(lk)} TO CURRENT_USER WITH INHERIT TRUE, SET TRUE")

    async def _lock_objects(self, database: str, role: str) -> None:
        """Make the team read-only in a way its role can't undo (see the module docstring)."""
        rl, lk = ident(role), ident(lock_role(role))
        async with self.connect(database) as conn:
            # The admin's own session must write here (the database default is read-only).
            await conn.execute("SET default_transaction_read_only = off")
            await conn.execute(f"SET lock_timeout = '{self.lock_timeout}'")
            async with conn.transaction():
                await self._save_routine_rights(conn, role)
                await conn.execute(f"REVOKE CREATE ON SCHEMA public FROM {rl}")
                # A new owner needs CREATE on the schema, only while ownership moves.
                await conn.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {lk}")
                await conn.execute(f"REASSIGN OWNED BY {rl} TO {lk}")
                await conn.execute(f"REVOKE CREATE ON SCHEMA public FROM {lk}")
                await conn.execute(
                    f"REVOKE EXECUTE ON ALL ROUTINES IN SCHEMA public FROM PUBLIC, {rl}, {lk}"
                )
                # R-02: grants the team made before the lock (to PUBLIC, of which it is a
                # member, or to itself) survive REASSIGN with the new owner as grantor. Take
                # them all back, down to columns and large objects, then give back reads.
                await conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
                await conn.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, {rl}")
                await conn.execute(
                    f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, {rl}"
                )
                for row in await conn.fetch(
                    "SELECT c.oid::regclass::text AS rel, quote_ident(a.attname) AS col"
                    " FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = 'public' AND a.attacl IS NOT NULL AND a.attnum > 0"
                ):
                    await conn.execute(
                        f"REVOKE ALL ({row['col']}) ON {row['rel']} FROM PUBLIC, {rl}"
                    )
                for oid in await conn.fetch(
                    "SELECT oid FROM pg_largeobject_metadata WHERE lomacl IS NOT NULL"
                ):
                    await conn.execute(
                        f"REVOKE ALL ON LARGE OBJECT {int(oid['oid'])} FROM PUBLIC, {rl}"
                    )
                await conn.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {rl}")

    async def _save_routine_rights(self, conn: asyncpg.Connection, role: str) -> None:
        """Before the lock revokes ``EXECUTE`` on the team's routines: who of ``PUBLIC`` and
        the team could run each one, so unlocking gives back only that (a team that revoked
        ``EXECUTE`` from ``PUBLIC`` itself keeps it revoked). Only routines the team still
        owns are saved, so a check repeating the lock never overwrites what the first saw."""
        schema = ident(LOCK_SCHEMA)
        await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        await conn.execute(f"REVOKE ALL ON SCHEMA {schema} FROM PUBLIC")
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS pathcreators_lock.routine_execute (routine oid PRIMARY KEY,"
            " public_had boolean NOT NULL, team_had boolean NOT NULL)"
        )
        await conn.execute(
            "INSERT INTO pathcreators_lock.routine_execute"
            " SELECT p.oid, coalesce(0 = ANY (runs.grantees), false),"
            " coalesce(r.oid = ANY (runs.grantees), false)"
            " FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " JOIN pg_roles r ON r.oid = p.proowner"
            " CROSS JOIN LATERAL (SELECT array_agg(a.grantee) AS grantees FROM aclexplode("
            "  coalesce(p.proacl, acldefault('f', p.proowner))) a"
            "  WHERE a.privilege_type = 'EXECUTE') runs"
            " WHERE n.nspname = 'public' AND r.rolname = $1"
            " ON CONFLICT (routine) DO NOTHING",
            role,
        )

    async def _unlock_objects(self, database: str, role: str) -> None:
        """Hand the team's objects back (a no-op on a database that was never locked)."""
        rl, lk = ident(role), lock_role(role)
        async with self.connect(database) as conn:
            # The admin's own session must write here (the database default is read-only).
            await conn.execute("SET default_transaction_read_only = off")
            await conn.execute(f"SET lock_timeout = '{self.lock_timeout}'")
            async with conn.transaction():
                held = await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM pg_shdepend d JOIN pg_database b"
                    " ON b.oid = d.dbid WHERE b.datname = current_database()"
                    " AND d.deptype = 'o' AND d.refobjid = $1::regrole)",
                    lk,
                )
                await conn.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {rl}")
                if held:
                    await conn.execute(f"REASSIGN OWNED BY {ident(lk)} TO {rl}")
                saved = await conn.fetchval(
                    "SELECT to_regclass($1)", f"{LOCK_SCHEMA}.routine_execute"
                )
                if saved is not None:
                    # Only what the lock took: EXECUTE for PUBLIC and the team, where it was.
                    for row in await conn.fetch(
                        "SELECT p.oid::regprocedure::text AS routine, s.public_had, s.team_had"
                        " FROM pathcreators_lock.routine_execute s"
                        " JOIN pg_proc p ON p.oid = s.routine"
                    ):
                        to = [
                            grantee
                            for grantee, had in (
                                ("PUBLIC", row["public_had"]),
                                (rl, row["team_had"]),
                            )
                            if had
                        ]
                        if to:
                            await conn.execute(
                                f"GRANT EXECUTE ON ROUTINE {row['routine']} TO {', '.join(to)}"
                            )
                    await conn.execute(f"DROP SCHEMA {ident(LOCK_SCHEMA)} CASCADE")

    async def _team_owns_objects(self, conn: asyncpg.Connection, database: str, role: str) -> bool:
        """Whether the team role still owns anything in its database (a lock not landed yet,
        or a large object created past it)."""
        return bool(
            await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_shdepend d JOIN pg_database b"
                " ON b.oid = d.dbid WHERE b.datname = $1 AND d.deptype = 'o'"
                " AND d.refobjid = $2::regrole)",
                database,
                role,
            )
        )

    async def size_bytes(self, database: str) -> int | None:
        async with self.connect() as conn:
            value = await conn.fetchval(
                "SELECT pg_database_size(datname) FROM pg_database WHERE datname = $1", database
            )
        return None if value is None else int(value)

    async def enforce_size(
        self,
        *,
        database: str,
        role: str,
        limit_mb: int,
        previous: SizeState | None,
        cleanup_open: bool = False,
        previous_bytes: int | None = None,
    ) -> tuple[SizeState, int]:
        """Measure the database and apply the size policy. Returns the new state and size.

        ``previous_bytes`` is the size the last check recorded. A database already read-only
        that grew since then is being written past its lock (large objects, which Postgres
        lets any role create once it switches read-only off in its session): it is stopped
        at once, without waiting for 120 %."""
        db, rl = ident(database), ident(role)
        async with self.connect() as conn:
            size = await conn.fetchval("SELECT pg_database_size($1::text)", database)
            state = decide_size_state(int(size), limit_mb, previous, cleanup_open=cleanup_open)
            if (
                state is SizeState.READ_ONLY
                and previous is SizeState.READ_ONLY
                and previous_bytes is not None
                and int(size) > previous_bytes + GROWTH_SLACK_BYTES
            ):
                log.warning("teams_db.grew_while_locked", database=database, bytes=int(size))
                state = SizeState.STOPPED
            locked = state in (SizeState.READ_ONLY, SizeState.STOPPED)
            limit = 0 if state is SizeState.STOPPED else self.role_settings.connection_limit
            await self._apply_role_settings(conn, role)
            await self._ensure_lock_role(conn, role)
            if locked:
                await conn.execute(f"ALTER DATABASE {db} SET default_transaction_read_only = on")
                await conn.execute(f"REVOKE TEMPORARY ON DATABASE {db} FROM {rl}")
            else:
                await conn.execute(f"ALTER DATABASE {db} RESET default_transaction_read_only")
                await conn.execute(f"GRANT CONNECT, TEMPORARY ON DATABASE {db} TO {rl}")
            if not locked:
                await conn.execute(f"ALTER ROLE {rl} CONNECTION LIMIT {int(limit)}")
            else:
                newly_locked = previous not in (SizeState.READ_ONLY, SizeState.STOPPED)
                if (
                    newly_locked
                    or state is SizeState.STOPPED
                    or await self._team_owns_objects(conn, database, role)
                ):
                    # Open sessions keep the old default and hold locks on the tables about
                    # to change owner: end them so the lock applies now. No new session may
                    # start until the owner has changed (F-08): a team reconnecting in a loop
                    # would take a table first and hold it, its own timeouts set to 0, until
                    # the change gives up. A team that still owns objects means the last
                    # check's lock gave up: its sessions are ended again.
                    await conn.execute(f"ALTER ROLE {rl} CONNECTION LIMIT 0")
                    await conn.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                        " WHERE datname = $1 AND usename = $2",
                        database,
                        role,
                    )
                try:
                    # Every check, not only on the change: idempotent, and it also covers a
                    # database locked before ownership was part of the lock.
                    await self._lock_objects(database, role)
                except (asyncpg.LockNotAvailableError, asyncpg.DeadlockDetectedError):
                    # The state is still returned and recorded: the database stays read-only
                    # by default, growth while locked is still caught, and the next check
                    # (in seconds: the near-limit job) ends the sessions and tries again.
                    log.warning("teams_db.lock_incomplete", database=database)
                finally:
                    await conn.execute(f"ALTER ROLE {rl} CONNECTION LIMIT {int(limit)}")
        if not locked:
            await self._unlock_objects(database, role)
        if state != previous:
            log.info("teams_db.size_state", database=database, state=state.value, bytes=int(size))
        return state, int(size)

    async def compact(self, *, database: str, role: str, limit: str = "10min") -> None:
        """``VACUUM FULL`` as the team role, inside its database, so deleted rows give their
        space back. The admin may act as the role because it created it (DigitalOcean's
        doadmin is not a superuser)."""
        rl = ident(role)
        if not _TIMEOUT.match(limit):
            raise ValueError(f"limit {limit!r} must look like 30s, 500ms or 1min")
        async with self.connect() as conn:
            await conn.execute(f"GRANT {rl} TO CURRENT_USER WITH INHERIT TRUE, SET TRUE")
            await self._ensure_lock_role(conn, role)
        async with self.connect(database) as conn:
            # Compaction must work on a locked (read-only) database too, where the lock role
            # owns the tables: VACUUM FULL as each owner.
            for owner in (rl, ident(lock_role(role))):
                await conn.execute(f"SET ROLE {owner}")
                try:
                    await conn.execute(f"SET statement_timeout = '{limit}'")
                    await conn.execute("SET default_transaction_read_only = off")
                    await conn.execute("VACUUM FULL")
                finally:
                    await conn.execute("RESET ROLE")
