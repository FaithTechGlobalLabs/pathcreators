"""The admin bootstrap command (python -m pathcreators.domain.users)."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.domain.users import cli
from pathcreators.domain.users.cli import main
from tests.db._auth_support import truncate
from tests.db._events_support import insert_event


@pytest.fixture
def cli_db(migrated_database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    asyncio.run(truncate(migrated_database_url))


def _new_event(database_url: str) -> uuid.UUID:
    async def run() -> uuid.UUID:
        engine = create_async_engine(database_url)
        async with engine.begin() as conn:
            event_id = await insert_event(conn)
        await engine.dispose()
        return event_id

    return asyncio.run(run())


@pytest.mark.usefixtures("cli_db")
def test_grant_list_and_revoke(
    capsys: pytest.CaptureFixture[str], migrated_database_url: str
) -> None:
    assert main(["grant", "--email", "Root@Example.org", "--role", "admin"]) == 0
    out = capsys.readouterr().out
    assert "Created an account for root@example.org" in out
    assert "Granted admin to root@example.org (every event)" in out

    assert main(["grant", "--email", "root@example.org", "--role", "admin"]) == 0
    assert "already has admin" in capsys.readouterr().out

    event = _new_event(migrated_database_url)
    assert (
        main(
            [
                "grant",
                "--email",
                "sam@example.org",
                "--role",
                "event-manager",
                "--event",
                str(event),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["list"]) == 0
    listing = capsys.readouterr().out
    assert "admin" in listing
    assert "root@example.org  (every event)" in listing
    assert f"sam@example.org  (event {event})" in listing

    # The last admin can't be removed (the People page's rule and lock).
    capsys.readouterr()
    assert main(["revoke", "--email", "root@example.org", "--role", "admin"]) == 2
    assert "no FaithTech admin" in capsys.readouterr().out
    assert main(["grant", "--email", "lee@example.org", "--role", "admin"]) == 0
    assert main(["revoke", "--email", "root@example.org", "--role", "admin"]) == 0
    assert main(["revoke", "--email", "root@example.org", "--role", "admin"]) == 1
    capsys.readouterr()
    assert main(["list"]) == 0
    assert "root@example.org" not in capsys.readouterr().out


@pytest.mark.usefixtures("cli_db")
def test_refuses_what_cannot_be_granted(capsys: pytest.CaptureFixture[str]) -> None:
    event = str(uuid.uuid4())
    assert main(["grant", "--email", "x@example.org", "--role", "admin", "--event", event]) == 2
    assert "platform-wide" in capsys.readouterr().out
    assert main(["grant", "--email", "not-an-email", "--role", "admin"]) == 2
    with pytest.raises(SystemExit):
        main(["grant", "--email", "x@example.org", "--role", "leader"])


@pytest.mark.usefixtures("cli_db")
def test_grant_for_an_unknown_event_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    missing = str(uuid.uuid4())
    args = ["grant", "--email", "sam@example.org", "--role", "event-manager", "--event", missing]
    assert main(args) == 2
    out = capsys.readouterr().out
    assert f"There's no event with id {missing}" in out
    assert "Created an account" not in out  # rolled back with the grant
    assert main(["list"]) == 0
    assert "sam@example.org" not in capsys.readouterr().out


@pytest.mark.usefixtures("cli_db")
def test_other_database_refusals_are_not_called_a_missing_event(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    class UniqueViolationError(Exception):
        sqlstate = "23505"

    async def refuse(*args: object, **kwargs: object) -> bool:
        raise IntegrityError("INSERT INTO role_grants ...", {}, UniqueViolationError())

    monkeypatch.setattr(cli, "grant_role", refuse)
    args = ["grant", "--email", "sam@example.org", "--role", "event-manager"]
    assert main(args) == 2
    out = capsys.readouterr().out
    assert "The database refused the grant, so nothing changed." in out
    assert "no event" not in out


@pytest.mark.usefixtures("cli_db")
def test_purge_command(capsys: pytest.CaptureFixture[str]) -> None:
    from pathcreators.security.auth.cli import main as auth_main

    assert auth_main(["purge"]) == 0
    assert "Deleted 0 expired session(s) and 0 old sign-in email(s)." in capsys.readouterr().out
