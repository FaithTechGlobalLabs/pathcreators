"""TeamsDatabaseAdmin on a real Postgres 16 (the test container stands in for the teams
server; TLS is covered on the k3d stand-in, ``tests/db/k8s``). Roles and databases use the
``pc_e07s1_`` prefix and are dropped afterwards.

Covers DATA-01 (own database and credentials, no access to another team's or the maintenance
databases, the platform owns the database) and DATA-03 (read-only at the limit with a clear
error, stopped at 120 %, recovery through a cleanup window and compaction).
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from pathcreators.integrations.teams_database import RoleSettings, SizeState, TeamsDatabaseAdmin
from pathcreators.integrations.teams_database.admin import lock_role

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
        # What a provider gives its admin to set a session limit (R-04); see
        # test_without_the_set_privilege_the_temp_file_limit_is_skipped for when it doesn't.
        await root.execute(f'GRANT SET ON PARAMETER temp_file_limit TO "{name}"')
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
        await root.execute(f'REVOKE SET ON PARAMETER temp_file_limit FROM "{name}"')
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

    async def check(
        previous: SizeState | None, cleanup: bool = False, limit: int | None = None
    ) -> tuple[SizeState, int]:
        return await admin.enforce_size(
            database=a.name,
            role=a.name,
            limit_mb=limit or limit_mb,
            previous=previous,
            cleanup_open=cleanup,
        )

    state, _ = await check(None)
    assert state is SizeState.OK

    conn = await connect_as(database_url, a)
    await conn.execute("CREATE TABLE blob (v text)")
    await conn.execute("CREATE VIEW blob_count AS SELECT count(*) AS n FROM blob")
    # A SECURITY DEFINER function would write as whoever owns it.
    await conn.execute(
        "CREATE FUNCTION sneak() RETURNS void SECURITY DEFINER LANGUAGE sql"
        " AS $$ INSERT INTO blob VALUES ('sneaked') $$"
    )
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
        assert await conn.fetchval("SELECT n > 0 FROM blob_count")  # through views too
        # F-08: switching read-only off in the session no longer lets the team write.
        await conn.execute("SET default_transaction_read_only = off")
        await conn.execute("GRANT INSERT ON blob TO CURRENT_USER")  # "no privileges granted"
        for bypass in (
            "INSERT INTO blob VALUES ('x')",
            "DELETE FROM blob",
            "ALTER TABLE blob OWNER TO CURRENT_USER",
            "CREATE TABLE more (v text)",
            "CREATE TEMP TABLE scratch (v text)",
            "SELECT sneak()",
        ):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(bypass)
        async with conn.transaction(readonly=False):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute("INSERT INTO blob VALUES ('begin read write')")
        # A role may reset its own timeouts; the next check puts them back.
        await conn.execute(f'ALTER ROLE "{a.name}" RESET statement_timeout')
    finally:
        await conn.close()
    state, _ = await check(state)
    assert state is SizeState.READ_ONLY
    async with admin.connect() as root:
        settings = await root.fetchval(
            "SELECT setconfig FROM pg_db_role_setting WHERE setrole = $1::regrole"
            " AND setdatabase = 0",
            a.name,
        )
    assert "statement_timeout=30s" in settings
    # Compaction works on a locked database (as the owner of its tables now).
    await admin.compact(database=a.name, role=a.name)

    # 120 % stops new connections.
    size = await admin.size_bytes(a.name) or 0
    state, _ = await check(state, limit=math.floor(size / MB / 1.25))
    assert state is SizeState.STOPPED
    with pytest.raises(asyncpg.TooManyConnectionsError):
        await connect_as(database_url, a)

    # Recovery without raising the limit: cleanup window, delete, compact, end.
    state, _ = await check(state, cleanup=True)
    assert state is SizeState.CLEANUP
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("DELETE FROM blob")
        await conn.execute("SELECT sneak()")  # its objects and routines are its own again
        await conn.execute("DELETE FROM blob")
    finally:
        await conn.close()
    await admin.compact(database=a.name, role=a.name)
    state, size = await check(state)
    assert state is SizeState.OK, size
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("INSERT INTO blob VALUES ('writable again')")
        await conn.execute("CREATE TABLE more (v text)")
        await conn.execute("CREATE TEMP TABLE scratch (v text)")
        owner = await conn.fetchval(
            "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE relname = 'blob'"
        )
        assert owner == a.name
    finally:
        await conn.close()


async def _lock(admin: TeamsDatabaseAdmin, team: TeamDb) -> tuple[SizeState, int]:
    """Read-only now: a limit just under the database's size (a fresh one is over 5 MB, so
    whole megabytes keep it under 120 %). Returns the state and the limit used."""
    size = await admin.size_bytes(team.name) or 0
    limit = math.floor(size / MB)
    state, _ = await admin.enforce_size(
        database=team.name, role=team.name, limit_mb=limit, previous=None
    )
    return state, limit


async def test_grants_made_before_the_lock_dont_undo_it(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    """R-02 (the E14.S6 probe): grants the team made to PUBLIC, of which it is a member,
    survive REASSIGN; the lock takes them back, down to columns and large objects."""
    a, _ = teams
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("CREATE TABLE granted (x int)")
        await conn.execute("CREATE TABLE by_column (x int)")
        await conn.execute("CREATE SEQUENCE counter")
        await conn.execute("INSERT INTO granted VALUES (1)")
        await conn.execute("GRANT ALL ON granted TO PUBLIC")
        await conn.execute("GRANT INSERT (x), UPDATE (x) ON by_column TO PUBLIC")
        await conn.execute("GRANT ALL ON SEQUENCE counter TO PUBLIC")
        blob = await conn.fetchval("SELECT lo_from_bytea(0, 'kept')")
        await conn.execute(f"GRANT ALL ON LARGE OBJECT {blob} TO PUBLIC")
    finally:
        await conn.close()
    assert (await _lock(admin, a))[0] is SizeState.READ_ONLY

    conn = await connect_as(database_url, a)
    try:
        await conn.execute("SET default_transaction_read_only = off")
        for bypass in (
            "INSERT INTO granted SELECT generate_series(1, 1000)",
            "INSERT INTO by_column VALUES (1)",
            "UPDATE granted SET x = 2",
            "SELECT nextval('counter')",
            f"SELECT lo_put({blob}, 0, 'overwritten')",
        ):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(bypass)
        assert await conn.fetchval("SELECT count(*) FROM granted") == 1  # reads still work
    finally:
        await conn.close()


async def _owner(admin: TeamsDatabaseAdmin, team: TeamDb, table: str) -> str:
    async with admin.connect(team.name) as conn:
        return str(
            await conn.fetchval(
                "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE relname = $1", table
            )
        )


async def _make_held_table(database_url: str, team: TeamDb) -> None:
    conn = await connect_as(database_url, team)
    try:
        await conn.execute("CREATE TABLE held (x int)")
        await conn.execute("INSERT INTO held VALUES (1)")
    finally:
        await conn.close()


class Squatter:
    """A team that reconnects the moment its session is ended, turns its own timeouts off and
    holds a read lock on table ``held`` in an open transaction (F-08, the batch-1 review)."""

    def __init__(self, database_url: str, team: TeamDb) -> None:
        self.database_url, self.team = database_url, team
        self.sessions = 0
        self.holding = asyncio.Event()
        self.refused = False
        self.tried_again = asyncio.Event()
        """Set once the first session was ended and the team got back in, or was refused."""

    async def run(self) -> None:
        while True:
            try:
                conn = await connect_as(self.database_url, self.team)
            except asyncpg.TooManyConnectionsError:
                self.refused = True
                self.tried_again.set()
                await asyncio.sleep(0.005)
                continue
            try:
                await conn.execute("SET statement_timeout = 0")
                await conn.execute("SET idle_in_transaction_session_timeout = 0")
                await conn.execute("BEGIN")
                await conn.execute("SELECT count(*) FROM held")
                self.sessions += 1
                self.holding.set()
                if self.sessions > 1:
                    self.tried_again.set()
                await conn.execute("SELECT pg_sleep(600)")
            except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError):
                pass  # ended by the admin: straight back in
            finally:
                conn.terminate()


async def test_a_team_reconnecting_in_a_loop_cant_hold_off_the_lock(
    database_url: str,
    admin: TeamsDatabaseAdmin,
    teams: list[TeamDb],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F-08 (batch-1 review): between ending the team's sessions and changing the owner of its
    tables, a team that reconnects at once could take a table and hold it until the change
    gave up, so the lock never landed and every check repeated the race. The connection limit
    is 0 for that window: the team stays out and the lock lands."""
    a, _ = teams
    await _make_held_table(database_url, a)
    squatter = Squatter(database_url, a)
    task = asyncio.create_task(squatter.run())
    await asyncio.wait_for(squatter.holding.wait(), 10)
    lock_objects = admin._lock_objects

    async def after_the_sessions_end(database: str, role: str) -> None:
        # The window the review found: give the team every chance to get back in first.
        await asyncio.wait_for(squatter.tried_again.wait(), 10)
        await lock_objects(database, role)

    monkeypatch.setattr(admin, "_lock_objects", after_the_sessions_end)
    try:
        state, _ = await _lock(admin, a)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    assert state is SizeState.READ_ONLY
    assert (squatter.refused, squatter.sessions) == (True, 1)
    assert await _owner(admin, a, "held") == lock_role(a.name)
    async with admin.connect() as conn:
        limit = await conn.fetchval("SELECT rolconnlimit FROM pg_roles WHERE rolname = $1", a.name)
    assert limit == 3  # reads work again once the lock has landed


async def test_a_lock_that_gives_up_is_recorded_and_lands_at_the_next_check(
    database_url: str,
    admin: TeamsDatabaseAdmin,
    teams: list[TeamDb],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F-08: if the change of owner gives up anyway (a lock it can't end), read-only is still
    recorded, so growth while locked is caught, and the next check ends the team's sessions
    again and lands it."""
    a, _ = teams
    await _make_held_table(database_url, a)
    monkeypatch.setattr(admin, "lock_timeout", "200ms")
    async with admin.connect(a.name) as other:  # not a team session: the lock can't end it
        await other.execute(f'SET ROLE "{a.name}"')
        await other.execute("BEGIN")
        await other.execute("LOCK TABLE held IN ACCESS SHARE MODE")
        state, limit = await _lock(admin, a)
        await other.execute("ROLLBACK")
    assert state is SizeState.READ_ONLY
    assert await _owner(admin, a, "held") == a.name  # not landed yet

    team = await connect_as(database_url, a)  # back in, holding the table again
    try:
        await team.execute("BEGIN")
        await team.execute("SELECT count(*) FROM held")
        size = await admin.size_bytes(a.name)
        state, _ = await admin.enforce_size(
            database=a.name, role=a.name, limit_mb=limit, previous=state, previous_bytes=size
        )
    finally:
        team.terminate()
    assert state is SizeState.READ_ONLY
    assert await _owner(admin, a, "held") == lock_role(a.name)


async def test_unlocking_gives_back_only_the_routine_rights_the_lock_took(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    """The lock revokes EXECUTE on the team's routines (a SECURITY DEFINER one would run as the
    lock role); unlocking gives back what each had, not EXECUTE to PUBLIC on everything."""
    a, _ = teams
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("CREATE FUNCTION open_fn() RETURNS int LANGUAGE sql AS 'SELECT 1'")
        await conn.execute("CREATE FUNCTION closed_fn() RETURNS int LANGUAGE sql AS 'SELECT 2'")
        await conn.execute("REVOKE EXECUTE ON FUNCTION closed_fn() FROM PUBLIC")
    finally:
        await conn.close()

    async def who_runs() -> dict[str, list[str]]:
        async with admin.connect(a.name) as c:
            rows = await c.fetch(
                "SELECT p.proname, array_agg(CASE WHEN x.grantee = 0 THEN 'PUBLIC'"
                " ELSE pg_get_userbyid(x.grantee) END ORDER BY x.grantee) AS who"
                " FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x"
                " WHERE p.proname IN ('open_fn', 'closed_fn') AND x.privilege_type = 'EXECUTE'"
                " GROUP BY p.proname"
            )
        return {r["proname"]: list(r["who"]) for r in rows}

    before = await who_runs()
    assert before == {"open_fn": ["PUBLIC", a.name], "closed_fn": [a.name]}
    state, limit = await _lock(admin, a)
    assert state is SizeState.READ_ONLY
    assert await who_runs() == {}
    conn = await connect_as(database_url, a)
    try:  # what the lock saved is the admin's alone
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetch("SELECT * FROM pathcreators_lock.routine_execute")
    finally:
        await conn.close()
    state, _ = await admin.enforce_size(  # a repeated check must not save the revoked state
        database=a.name, role=a.name, limit_mb=limit, previous=state
    )
    state, _ = await admin.enforce_size(database=a.name, role=a.name, limit_mb=1024, previous=state)
    assert state is SizeState.OK
    assert await who_runs() == before
    async with admin.connect(a.name) as c:
        assert await c.fetchval("SELECT to_regnamespace('pathcreators_lock')") is None


async def test_a_locked_database_that_grows_is_stopped_at_the_next_check(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    """R-02/R-04: Postgres lets any role create large objects once it switches read-only off;
    a locked database that grows anyway is stopped at the next check, not at 120 %."""
    a, _ = teams
    state, limit = await _lock(admin, a)
    assert state is SizeState.READ_ONLY
    size = await admin.size_bytes(a.name) or 0
    state, before = await admin.enforce_size(
        database=a.name, role=a.name, limit_mb=limit, previous=SizeState.READ_ONLY,
        previous_bytes=size,
    )  # fmt: skip
    assert state is SizeState.READ_ONLY  # no growth, no stop
    conn = await connect_as(database_url, a)
    try:
        await conn.execute("SET default_transaction_read_only = off")
        # About 6 MB that doesn't compress.
        await conn.execute(
            "SELECT lo_from_bytea(0, decode(string_agg(md5(random()::text), ''), 'hex'))"
            " FROM generate_series(1, 400000)"
        )
    finally:
        await conn.close()
    state, _ = await admin.enforce_size(
        database=a.name, role=a.name, limit_mb=limit, previous=SizeState.READ_ONLY,
        previous_bytes=before,
    )  # fmt: skip
    assert state is SizeState.STOPPED
    with pytest.raises(asyncpg.TooManyConnectionsError):
        await connect_as(database_url, a)


async def test_team_sessions_get_a_temp_file_limit_they_cant_lift(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    """R-04: a query that spills to disk can't fill the shared server."""
    a, _ = teams
    conn = await connect_as(database_url, a)
    try:
        assert await conn.fetchval("SHOW temp_file_limit") == "1GB"
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("SET temp_file_limit = -1")
    finally:
        await conn.close()


async def test_without_the_set_privilege_the_temp_file_limit_is_skipped(
    database_url: str, admin: TeamsDatabaseAdmin, teams: list[TeamDb]
) -> None:
    """An admin without SET on temp_file_limit still provisions and enforces sizes (the limit
    is then set for the whole server: go-live)."""
    a, _ = teams
    async with admin.connect() as conn:
        name = await conn.fetchval("SELECT current_user")
    root = await asyncpg.connect(plain(database_url))
    try:
        await root.execute(f'REVOKE SET ON PARAMETER temp_file_limit FROM "{name}"')
        await root.execute(f'ALTER ROLE "{a.name}" RESET temp_file_limit')
    finally:
        await root.close()
    state, _ = await admin.enforce_size(database=a.name, role=a.name, limit_mb=1024, previous=None)
    assert state is SizeState.OK
