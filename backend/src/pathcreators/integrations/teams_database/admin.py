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
  100 %                   ``default_transaction_read_only = on``, open sessions ended:
                          writes fail with "cannot execute INSERT in a read-only
                          transaction", reads work
  120 %                   the role's connection limit drops to 0 (a team can switch
                          read-only off in its own session; this stops that)
  back under 80 %         unlocked (only then: no flapping around 100 %)
  ======================  ============================================================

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

    def __post_init__(self) -> None:
        if self.connection_limit < 1:
            raise ValueError("connection_limit must be at least 1")
        for value in (self.statement_timeout, self.idle_in_transaction_timeout):
            if not _TIMEOUT.match(value):
                raise ValueError(f"timeout {value!r} must look like 30s, 500ms or 1min")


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


class TeamsDatabaseAdmin:
    def __init__(self, admin_url: str, *, role_settings: RoleSettings | None = None) -> None:
        self._url = _plain_dsn(admin_url)
        self.role_settings = role_settings or RoleSettings()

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
            await conn.execute(f"ALTER ROLE {rl} SET statement_timeout = '{rs.statement_timeout}'")
            await conn.execute(
                f"ALTER ROLE {rl} SET idle_in_transaction_session_timeout = "
                f"'{rs.idle_in_transaction_timeout}'"
            )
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
    ) -> tuple[SizeState, int]:
        """Measure the database and apply the size policy. Returns the new state and size."""
        db, rl = ident(database), ident(role)
        async with self.connect() as conn:
            size = await conn.fetchval("SELECT pg_database_size($1::text)", database)
            state = decide_size_state(int(size), limit_mb, previous, cleanup_open=cleanup_open)
            locked = state in (SizeState.READ_ONLY, SizeState.STOPPED)
            limit = 0 if state is SizeState.STOPPED else self.role_settings.connection_limit
            if locked:
                await conn.execute(f"ALTER DATABASE {db} SET default_transaction_read_only = on")
            else:
                await conn.execute(f"ALTER DATABASE {db} RESET default_transaction_read_only")
            await conn.execute(f"ALTER ROLE {rl} CONNECTION LIMIT {int(limit)}")
            newly_locked = locked and previous not in (SizeState.READ_ONLY, SizeState.STOPPED)
            if newly_locked or state is SizeState.STOPPED:
                # Open sessions keep the old default: end them so the lock applies now.
                await conn.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                    " WHERE datname = $1 AND usename = $2",
                    database,
                    role,
                )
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
        async with self.connect(database) as conn:
            await conn.execute(f"SET ROLE {rl}")
            try:
                await conn.execute(f"SET statement_timeout = '{limit}'")
                # Compaction must work on a locked (read-only) database too.
                await conn.execute("SET default_transaction_read_only = off")
                await conn.execute("VACUUM FULL")
            finally:
                await conn.execute("RESET ROLE")
