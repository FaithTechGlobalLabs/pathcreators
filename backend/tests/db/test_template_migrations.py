"""The starter template's migrations (E07.S5 T1: DATA-02, D-08) against a team database with
exactly the rights a team gets: the platform admin provisions it (``TeamsDatabaseAdmin``, not a
superuser, like DigitalOcean's doadmin), and the template's own ``python -m app.migrate`` runs as
the team role, the way the ``migrate`` init container does before every rollout.

The whole pipeline on the local staging cluster is ``tests/db/app_database``.
"""

from __future__ import annotations

import secrets
import shutil
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from pathcreators.integrations.teams_database import TeamsDatabaseAdmin
from tests.db.test_teams_database import admin

__all__ = ["admin"]

TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "team-repo"


class Team:
    def __init__(self, database_url: str, repo: Path) -> None:
        self.name = f"pc_e07s5_{uuid.uuid4().hex}"
        self.password = secrets.token_hex(16)
        self.repo = repo
        url = make_url(database_url)
        self.url = (
            f"postgresql://{self.name}:{self.password}@{url.host}:{url.port}/{self.name}"
            "?sslmode=disable"
        )

    def migrate(self, *, wait: str = "5", **settings: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "app.migrate"],
            cwd=self.repo,
            env={
                "DATABASE_URL": self.url,
                "MIGRATE_WAIT_SECONDS": wait,
                "PATH": "/usr/bin",
                **settings,
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def start(self, *, wait: str = "5") -> subprocess.Popen[str]:
        return subprocess.Popen(
            [sys.executable, "-m", "app.migrate"],
            cwd=self.repo,
            env={"DATABASE_URL": self.url, "MIGRATE_WAIT_SECONDS": wait, "PATH": "/usr/bin"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def add(self, name: str, sql: str) -> None:
        (self.repo / "migrations" / name).write_text(sql)

    async def fetch(self, sql: str) -> list[asyncpg.Record]:
        conn = await asyncpg.connect(self.url.replace("?sslmode=disable", ""), ssl=False)
        try:
            return list(await conn.fetch(sql))
        finally:
            await conn.close()


@pytest.fixture
async def team(database_url: str, admin: TeamsDatabaseAdmin, tmp_path: Path) -> AsyncIterator[Team]:
    repo = tmp_path / "repo"
    shutil.copytree(TEMPLATE, repo, ignore=shutil.ignore_patterns("__pycache__"))
    made = Team(database_url, repo)
    await admin.provision(database=made.name, role=made.name, password=made.password)
    yield made
    await admin.drop(database=made.name, role=made.name)


async def applied(team: Team) -> list[str]:
    return [r["name"] for r in await team.fetch("SELECT name FROM schema_migrations ORDER BY 1")]


async def test_the_first_deploy_creates_the_tables_as_the_team(team: Team) -> None:
    done = team.migrate()
    assert done.returncode == 0, done.stderr
    assert "Running migrations/001_create_visits.sql" in done.stderr
    owners = {
        r["tablename"]: r["tableowner"]
        for r in await team.fetch(
            "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public'"
        )
    }
    assert owners == {"visits": team.name, "schema_migrations": team.name}
    assert await applied(team) == ["001_create_visits.sql"]

    again = team.migrate()  # every pod start runs it: nothing to do is the normal case
    assert again.returncode == 0, again.stderr
    assert "up to date (1 migrations)" in again.stderr


async def test_a_new_file_adds_a_column_and_keeps_the_data(team: Team) -> None:
    assert team.migrate().returncode == 0
    conn_rows = await team.fetch("INSERT INTO visits DEFAULT VALUES RETURNING id")
    team.add("002_add_visit_page.sql", "ALTER TABLE visits ADD COLUMN IF NOT EXISTS page text;\n")
    done = team.migrate()
    assert done.returncode == 0, done.stderr
    rows = await team.fetch("SELECT id, page FROM visits")
    assert [(r["id"], r["page"]) for r in rows] == [(conn_rows[0]["id"], None)]
    assert await applied(team) == ["001_create_visits.sql", "002_add_visit_page.sql"]


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("CREATE SCHEMA ours;", "permission denied for database"),
        ('CREATE EXTENSION IF NOT EXISTS "pgcrypto";', "permission denied"),
        ("CREATE DATABASE another;", "CREATE DATABASE: you already have your own database"),
        ("ALTER DATABASE {db} SET default_transaction_read_only = off;", "must be owner"),
        ("CREATE ROLE helper;", "permission denied to create role"),
    ],
)
async def test_what_a_team_may_not_do_fails_the_whole_file_with_a_hint(
    team: Team, sql: str, said: str
) -> None:
    assert team.migrate().returncode == 0
    sql = sql.format(db=team.name)
    team.add("002_too_much.sql", f"ALTER TABLE visits ADD COLUMN page text;\n{sql}\n")
    done = team.migrate()
    assert done.returncode == 1
    assert "migrations/002_too_much.sql failed, so nothing in it was kept" in done.stderr
    assert said in done.stderr
    assert "What to do:" in done.stderr
    # All or nothing: the column from the same file isn't there, and the file can be fixed.
    columns = await team.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'visits'"
    )
    assert {r["column_name"] for r in columns} == {"id", "at"}
    assert await applied(team) == ["001_create_visits.sql"]


async def test_a_not_null_column_on_a_table_with_rows_fails_with_a_hint_and_can_be_fixed(
    team: Team,
) -> None:
    # It passes on an empty laptop table and fails live, where the table has rows (E09.S2).
    assert team.migrate().returncode == 0
    await team.fetch("INSERT INTO visits DEFAULT VALUES RETURNING id")
    team.add("002_add_visit_page.sql", "ALTER TABLE visits ADD COLUMN page text NOT NULL;\n")
    done = team.migrate()
    assert done.returncode == 1
    assert "contains null values (error 23502)" in done.stderr
    assert "NOT NULL DEFAULT" in done.stderr
    # The file never ran, so fixing that same file is the way out.
    team.add(
        "002_add_visit_page.sql",
        "ALTER TABLE visits ADD COLUMN page text NOT NULL DEFAULT '/';\n",
    )
    fixed = team.migrate()
    assert fixed.returncode == 0, fixed.stderr
    assert [r["page"] for r in await team.fetch("SELECT page FROM visits")] == ["/"]
    assert await applied(team) == ["001_create_visits.sql", "002_add_visit_page.sql"]


async def test_an_edited_file_that_already_ran_is_refused(team: Team) -> None:
    assert team.migrate().returncode == 0
    first = team.repo / "migrations" / "001_create_visits.sql"
    first.write_text(first.read_text() + "\nCREATE INDEX visits_at ON visits (at);\n")
    done = team.migrate()
    assert done.returncode == 1
    assert "001_create_visits.sql was changed after it ran" in done.stderr


async def test_at_the_size_limit_the_app_still_starts_but_a_change_explains_why_not(
    team: Team, admin: TeamsDatabaseAdmin
) -> None:
    assert team.migrate().returncode == 0
    state, _ = await admin.enforce_size(
        database=team.name, role=team.name, limit_mb=7, previous=None
    )
    assert state.value in ("read_only", "stopped")
    if state.value == "stopped":  # an empty database is ~7.3 MB; we want read-only, not stopped
        state, _ = await admin.enforce_size(
            database=team.name, role=team.name, limit_mb=8, previous=None
        )
        state, _ = await admin.enforce_size(
            database=team.name, role=team.name, limit_mb=7, previous=state
        )
    assert state.value == "read_only"
    # Nothing pending: the pod starts (reads, and the advisory lock, work when read-only).
    done = team.migrate()
    assert done.returncode == 0, done.stderr
    # Something pending: refused, with what to do.
    team.add("002_add_visit_page.sql", "ALTER TABLE visits ADD COLUMN page text;\n")
    done = team.migrate()
    assert done.returncode == 1
    assert "read-only transaction" in done.stderr
    assert "over its size limit" in done.stderr


async def test_two_pods_starting_at_once_run_each_file_once(team: Team) -> None:
    team.add(
        "002_slow.sql", "SELECT pg_sleep(1);\nCREATE TABLE notes (id bigserial PRIMARY KEY);\n"
    )
    first, second = team.start(), team.start()
    outputs = [p.communicate(timeout=60)[0] for p in (first, second)]
    assert [first.returncode, second.returncode] == [0, 0], outputs
    assert sum("Running migrations/002_slow.sql" in o for o in outputs) == 1
    assert await applied(team) == ["001_create_visits.sql", "002_slow.sql"]


def test_no_database_is_not_an_error(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "app.migrate"],
        cwd=TEMPLATE,
        env={"DATABASE_URL": "", "PATH": "/usr/bin", "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "Nothing to do" in done.stderr


async def test_an_unreachable_database_starts_the_app_anyway_and_says_so(team: Team) -> None:
    """Without the database nothing can be checked: the app starts (and shows "database
    unavailable") instead of not starting at all, and the deploy warns."""
    team.url = team.url.replace(f"/{team.name}?", "/not_ours?")  # refused: not its database
    done = team.migrate(wait="0")
    assert done.returncode == 0, done.stderr
    assert "MIGRATIONS NOT CHECKED: couldn't reach the database" in done.stderr
    assert "have NOT run" in done.stderr
    assert team.password not in done.stderr


async def test_a_stopped_database_starts_the_app_anyway(
    team: Team, admin: TeamsDatabaseAdmin
) -> None:
    assert team.migrate().returncode == 0
    state, _ = await admin.enforce_size(
        database=team.name, role=team.name, limit_mb=1, previous=None
    )
    assert state.value == "stopped"  # 120 %: the role's connection limit is 0
    done = team.migrate(wait="0")
    assert done.returncode == 0, done.stderr
    assert "MIGRATIONS NOT CHECKED" in done.stderr
    assert "too many connections" in done.stderr


def without(repo: Path, name: str) -> None:
    (repo / "migrations" / name).unlink()


async def test_an_older_version_restarts_after_a_newer_one_migrated(team: Team) -> None:
    """v2 ran 002 and 003; a v1 pod (only 001 in its image) restarts: it carries on."""
    assert team.migrate().returncode == 0
    team.add("002_add_visit_page.sql", "ALTER TABLE visits ADD COLUMN page text;\n")
    team.add("003_create_notes.sql", "CREATE TABLE notes (id bigserial PRIMARY KEY);\n")
    assert team.migrate().returncode == 0  # v2
    without(team.repo, "003_create_notes.sql")
    without(team.repo, "002_add_visit_page.sql")
    done = team.migrate()  # v1 again
    assert done.returncode == 0, done.stderr
    assert (
        "A newer version of the app ran migrations 002_add_visit_page.sql,"
        " 003_create_notes.sql on this database; continuing"
    ) in done.stderr


async def test_a_git_revert_deploys_and_the_file_comes_back_before_the_next(team: Team) -> None:
    assert team.migrate().returncode == 0
    added = "ALTER TABLE visits ADD COLUMN page text;\n"
    team.add("002_add_visit_page.sql", added)
    assert team.migrate().returncode == 0
    without(team.repo, "002_add_visit_page.sql")  # git revert of the commit that added it
    done = team.migrate()
    assert done.returncode == 0, done.stderr
    assert "ran migrations 002_add_visit_page.sql" in done.stderr
    # The next migration: the reverted file must be back first (history is append-only).
    team.add("003_create_notes.sql", "CREATE TABLE notes (id bigserial PRIMARY KEY);\n")
    done = team.migrate()
    assert done.returncode == 1
    assert "002_add_visit_page.sql has already run on this database, but the file is gone" in (
        done.stderr
    )
    assert "it won't run again" in done.stderr
    team.add("002_add_visit_page.sql", added)
    done = team.migrate()
    assert done.returncode == 0, done.stderr
    assert "Running migrations/003_create_notes.sql" in done.stderr
    assert "Running migrations/002" not in done.stderr


async def test_migrations_get_longer_than_the_apps_30_seconds(team: Team) -> None:
    team.add(
        "002_settings.sql",
        "CREATE TABLE seen AS SELECT current_setting('statement_timeout') AS statement,"
        " current_setting('lock_timeout') AS lock;\n",
    )
    assert team.migrate().returncode == 0
    [row] = await team.fetch("SELECT statement, lock FROM seen")
    assert (row["statement"], row["lock"]) == ("2min", "1min")
    [role] = await team.fetch("SELECT current_setting('statement_timeout') AS v")
    assert role["v"] == "30s"  # the team's own sessions keep the platform's limit


async def test_a_statement_that_runs_too_long_is_stopped_with_a_hint(team: Team) -> None:
    team.add("002_slow.sql", "SELECT pg_sleep(3);\n")
    done = team.migrate(MIGRATE_STATEMENT_TIMEOUT="1s")
    assert done.returncode == 1
    assert "statement timeout" in done.stderr
    assert "MIGRATE_STATEMENT_TIMEOUT" in done.stderr
    assert await applied(team) == ["001_create_visits.sql"]


async def test_waiting_for_another_deploy_gives_up_plainly(team: Team) -> None:
    holder = await asyncpg.connect(team.url.replace("?sslmode=disable", ""), ssl=False)
    try:
        await holder.execute("SELECT pg_advisory_lock(7301955)")
        done = team.migrate(MIGRATE_LOCK_TIMEOUT="1s")
    finally:
        await holder.close()
    assert done.returncode == 1
    assert "Another copy of the app has been running migrations for over 1s" in done.stderr


def test_a_bad_timeout_setting_is_refused() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "app.migrate"],
        cwd=TEMPLATE,
        env={
            "DATABASE_URL": "postgresql://x@127.0.0.1:1/x?sslmode=disable",
            "MIGRATE_STATEMENT_TIMEOUT": "forever",
            "PATH": "/usr/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 1
    assert "MIGRATE_STATEMENT_TIMEOUT must look like" in done.stderr
