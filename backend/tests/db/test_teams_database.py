"""TeamsDatabaseAdmin on a real Postgres 16 (the test container stands in for the teams
server; TLS is covered on the k3d stand-in, ``tests/db/k8s``). Roles and databases use the
``pc_e07s1_`` prefix and are dropped afterwards.

Covers DATA-01 (own database and credentials, no access to another team's or the maintenance
databases, the platform owns the database) and DATA-03 (read-only at the limit with a clear
error, stopped at 120 %, recovery through a cleanup window and compaction).
"""

from __future__ import annotations

import math
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from pathcreators.integrations.teams_database import RoleSettings, SizeState, TeamsDatabaseAdmin

MB = 1024 * 1024


@dataclass
class TeamDb:
    name: str
    password: str


def plain(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


@pytest.fixture
async def admin(database_url: str) -> AsyncIterator[TeamsDatabaseAdmin]:
    """Like DigitalOcean's doadmin: not a superuser, only CREATEROLE and CREATEDB. The
    server's own maintenance databases are locked down by the provider (here, the test's
    superuser), as on the managed service."""
    name, password = f"pc_e07s1_admin_{uuid.uuid4().hex[:8]}", secrets.token_hex(16)
    root = await asyncpg.connect(plain(database_url))
    try:
        await root.execute(
            f"CREATE ROLE \"{name}\" LOGIN CREATEROLE CREATEDB PASSWORD '{password}'"
        )
        await root.execute("REVOKE CONNECT ON DATABASE postgres FROM PUBLIC")
        await root.execute("REVOKE CONNECT ON DATABASE template1 FROM PUBLIC")
        await root.execute(f'GRANT CONNECT ON DATABASE postgres TO "{name}"')
    finally:
        await root.close()
    url = make_url(database_url).set(username=name, password=password, database="postgres")
    yield TeamsDatabaseAdmin(
        url.render_as_string(hide_password=False), role_settings=RoleSettings(connection_limit=3)
    )
    root = await asyncpg.connect(plain(database_url))
    try:
        await root.execute("GRANT CONNECT ON DATABASE postgres TO PUBLIC")
        await root.execute("GRANT CONNECT ON DATABASE template1 TO PUBLIC")
        await root.execute(f'DROP OWNED BY "{name}"')
        await root.execute(f'DROP ROLE "{name}"')
    finally:
        await root.close()


async def test_admin_is_not_a_superuser(admin: TeamsDatabaseAdmin) -> None:
    async with admin.connect() as conn:
        assert (
            await conn.fetchval("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
            is False
        )
    # It can't secure databases it doesn't own; it says so instead of failing.
    assert sorted(await admin.prepare_server(["postgres", "template1"])) == [
        "postgres",
        "template1",
    ]


@pytest.fixture
async def teams(admin: TeamsDatabaseAdmin) -> AsyncIterator[list[TeamDb]]:
    made = [TeamDb(f"pc_e07s1_{uuid.uuid4().hex}", secrets.token_hex(16)) for _ in range(2)]
    await admin.prepare_server(["postgres", "template1"])
    for t in made:
        await admin.provision(database=t.name, role=t.name, password=t.password)
    yield made
    for t in made:
        await admin.drop(database=t.name, role=t.name)


async def connect_as(
    database_url: str, team: TeamDb, database: str | None = None
) -> asyncpg.Connection:
    url = make_url(database_url).set(
        drivername="postgresql",
        username=team.name,
        password=team.password,
        database=database or team.name,
    )
    return await asyncpg.connect(url.render_as_string(hide_password=False))


async def test_team_owns_its_objects_but_not_the_database(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    a = teams[0]
    conn = await connect_as(database_url, a)
    try:
        await conn.execute(
            "CREATE TABLE visits (id serial PRIMARY KEY, at timestamptz DEFAULT now())"
        )
        await conn.execute("INSERT INTO visits DEFAULT VALUES")
        assert await conn.fetchval("SELECT count(*) FROM visits") == 1
        owner = await conn.fetchval(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()"
        )
        assert owner != a.name  # the platform admin owns it
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(f'ALTER DATABASE "{a.name}" SET default_transaction_read_only = off')
        limits = await conn.fetchrow(
            "SELECT rolconnlimit, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles"
            " WHERE rolname = $1",
            a.name,
        )
        assert tuple(limits) == (3, False, False, False)
    finally:
        await conn.close()


@pytest.mark.parametrize("target", ["other-team", "postgres", "template1"])
async def test_team_cannot_open_other_databases(
    database_url: str, teams: list[TeamDb], target: str
) -> None:
    a, b = teams
    database = b.name if target == "other-team" else target
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await connect_as(database_url, a, database)


async def test_wrong_password_is_refused(database_url: str, teams: list[TeamDb]) -> None:
    a, b = teams
    with pytest.raises(asyncpg.InvalidPasswordError):
        await connect_as(database_url, TeamDb(a.name, b.password))


async def test_role_password_is_stored_as_scram(database_url: str, teams: list[TeamDb]) -> None:
    root = await asyncpg.connect(plain(database_url))
    try:
        stored = await root.fetchval(
            "SELECT rolpassword FROM pg_authid WHERE rolname = $1", teams[0].name
        )
    finally:
        await root.close()
    assert stored.startswith("SCRAM-SHA-256$4096:")
    assert teams[0].password not in stored


async def test_provisioning_keeps_a_size_stop(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    a = teams[0]
    await admin.provision(database=a.name, role=a.name, password=a.password, stopped=True)
    with pytest.raises(asyncpg.TooManyConnectionsError):
        await connect_as(database_url, a)
    await admin.provision(database=a.name, role=a.name, password=a.password)
    conn = await connect_as(database_url, a)
    await conn.close()


async def test_provisioning_converges(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    a, _ = teams
    # A second run with a new password: same database, the new password works, data kept.
    conn = await connect_as(database_url, a)
    await conn.execute("CREATE TABLE kept (x int)")
    await conn.close()
    a.password = secrets.token_hex(16)
    await admin.provision(database=a.name, role=a.name, password=a.password)
    conn = await connect_as(database_url, a)
    try:
        assert await conn.fetchval("SELECT count(*) FROM kept") == 0
    finally:
        await conn.close()


async def fill(conn: asyncpg.Connection, megabytes: float) -> None:
    rows = int(megabytes * MB / 110)
    await conn.execute(
        "INSERT INTO blob SELECT md5(random()::text) || md5(random()::text)"
        " FROM generate_series(1, $1)",
        rows,
    )


async def test_size_limit_lifecycle(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    a, _ = teams
    base = await admin.size_bytes(a.name)
    assert base is not None
    limit_mb = math.ceil(base / MB) + 6

    async def check(previous: SizeState | None, cleanup: bool = False) -> tuple[SizeState, int]:
        return await admin.enforce_size(
            database=a.name, role=a.name, limit_mb=limit_mb, previous=previous, cleanup_open=cleanup
        )

    state, _ = await check(None)
    assert state is SizeState.OK

    conn = await connect_as(database_url, a)
    await conn.execute("CREATE TABLE blob (v text)")
    while (await admin.size_bytes(a.name) or 0) < limit_mb * MB * 1.02:
        await fill(conn, 1.5)
    await conn.close()

    state, _ = await check(SizeState.OK)
    assert state is SizeState.READ_ONLY
    conn = await connect_as(database_url, a)
    try:
        with pytest.raises(asyncpg.ReadOnlySQLTransactionError, match="read-only transaction"):
            await conn.execute("INSERT INTO blob VALUES ('x')")
        assert await conn.fetchval("SELECT count(*) > 0 FROM blob")  # reads still work
        # The documented bypass: a team can lift read-only in its own session ...
        await conn.execute("SET default_transaction_read_only = off")
        while (await admin.size_bytes(a.name) or 0) < limit_mb * MB * 1.22:
            await fill(conn, 1.5)
    finally:
        await conn.close()
    # ... which is why 120 % stops new connections.
    state, _ = await check(state)
    assert state is SizeState.STOPPED
    with pytest.raises(asyncpg.TooManyConnectionsError):
        await connect_as(database_url, a)

    # Recovery without raising the limit: cleanup window, delete, compact, end.
    state, _ = await check(state, cleanup=True)
    assert state is SizeState.CLEANUP
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("DELETE FROM blob")
    finally:
        await conn.close()
    await admin.compact(database=a.name, role=a.name)
    state, size = await check(state)
    assert state is SizeState.OK, size
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("INSERT INTO blob VALUES ('writable again')")
    finally:
        await conn.close()
