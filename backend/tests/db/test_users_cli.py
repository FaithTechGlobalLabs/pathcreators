"""The admin bootstrap command (python -m pathcreators.domain.users)."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from pathcreators.domain.users.cli import main
from tests.db._auth_support import truncate


@pytest.fixture
def cli_db(migrated_database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    asyncio.run(truncate(migrated_database_url))


@pytest.mark.usefixtures("cli_db")
def test_grant_list_and_revoke(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["grant", "--email", "Root@Example.org", "--role", "admin"]) == 0
    out = capsys.readouterr().out
    assert "Created an account for root@example.org" in out
    assert "Granted admin to root@example.org (every event)" in out

    assert main(["grant", "--email", "root@example.org", "--role", "admin"]) == 0
    assert "already has admin" in capsys.readouterr().out

    event = uuid.uuid4()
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
def test_purge_command(capsys: pytest.CaptureFixture[str]) -> None:
    from pathcreators.security.auth.cli import main as auth_main

    assert auth_main(["purge"]) == 0
    assert "Deleted 0 expired session(s) and 0 old sign-in email(s)." in capsys.readouterr().out
