"""E14.S6 review probe: does the teams-database read-only lock hold? (R-02, F-08)

Runs a given ``admin.py`` (``integrations/teams_database/admin.py``, from any branch) against
a throwaway Postgres and checks what a team role can still write once the size job has put
its database in READ_ONLY.

    git show chore/security-batch-1:backend/src/pathcreators/integrations/teams_database/admin.py \
        > /tmp/x/admin.py
    PC_PROBE_SUPERUSER_URL=postgresql://postgres:<pw>@127.0.0.1:<port>/postgres \
        uv run --project backend python scripts/review/f08_lock_probe.py /tmp/x/admin.py

The superuser URL is used only to create a non-superuser admin role (like DigitalOcean's
``doadmin``); everything after that runs as that admin or as the team. Passwords are
generated at runtime. Read-only for the repo: it touches only the database it is pointed at.
"""

from __future__ import annotations

import asyncio
import importlib.util
import math
import os
import secrets
import sys
from types import ModuleType
from urllib.parse import urlsplit, urlunsplit

import asyncpg


def load_admin(path: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location("probe_admin", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"can't load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["probe_admin"] = module
    spec.loader.exec_module(module)
    return module


def with_user(url: str, user: str, password: str, database: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    netloc = f"{user}:{password}@{host}:{parts.port or 5432}"
    return urlunsplit((parts.scheme, netloc, f"/{database}", "", ""))


async def attempt(conn: asyncpg.Connection, sql: str) -> str:
    try:
        await conn.execute(sql)
        return "ALLOWED"
    except asyncpg.PostgresError as error:
        return f"refused ({type(error).__name__})"


async def main(admin_path: str) -> int:
    su_url = os.environ["PC_PROBE_SUPERUSER_URL"]
    admin_mod = load_admin(admin_path)
    admin_pw, team_pw = secrets.token_hex(16), secrets.token_hex(16)

    su = await asyncpg.connect(su_url)
    await su.execute(f"CREATE ROLE pcadmin LOGIN CREATEROLE CREATEDB PASSWORD '{admin_pw}'")
    await su.close()

    admin = admin_mod.TeamsDatabaseAdmin(with_user(su_url, "pcadmin", admin_pw, "postgres"))
    await admin.provision(database="team_a", role="team_a", password=team_pw)
    team_url = with_user(su_url, "team_a", team_pw, "team_a")

    team = await asyncpg.connect(team_url)
    await team.execute("CREATE TABLE granted (x int)")
    await team.execute("CREATE TABLE control (x int)")
    await team.execute("INSERT INTO granted VALUES (1)")
    await team.execute("INSERT INTO control VALUES (1)")
    # The team's own grant, made while it is still under its limit.
    await team.execute("GRANT ALL ON granted TO PUBLIC")
    await team.close()

    size = await admin.size_bytes("team_a")
    limit_mb = max(1, math.floor(size / (1024 * 1024) / 1.05))
    state, _ = await admin.enforce_size(
        database="team_a", role="team_a", limit_mb=limit_mb, previous=None
    )
    print(f"size state after enforce_size: {state}")

    team = await asyncpg.connect(team_url)
    results = {
        "write with the read-only default": await attempt(team, "INSERT INTO control VALUES (2)"),
    }
    await team.execute("SET default_transaction_read_only = off")
    results |= {
        "INSERT into own table (no PUBLIC grant)": await attempt(
            team, "INSERT INTO control VALUES (3)"
        ),
        "INSERT into own table granted to PUBLIC before the lock": await attempt(
            team, "INSERT INTO granted SELECT generate_series(1, 1000)"
        ),
        "CREATE TABLE": await attempt(team, "CREATE TABLE fresh (x int)"),
        "large object lo_from_bytea": await attempt(
            team, "SELECT lo_from_bytea(0, decode(repeat('ab', 100000), 'hex'))"
        ),
        "SET statement_timeout = 0": await attempt(team, "SET statement_timeout = 0"),
    }
    await team.close()
    for name, outcome in results.items():
        print(f"{outcome:32} {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1])))
