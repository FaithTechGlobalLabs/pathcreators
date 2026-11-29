"""``seed-demo`` refuses anywhere but a local or test environment with a loopback database
(E12.S1): demo data can't be written to staging or production, even with a copied URL."""

from __future__ import annotations

import pytest
from sqlalchemy.engine import make_url

from pathcreators.console_overview.__main__ import main
from pathcreators.console_overview.demo import (
    DemoSeedRefusedError,
    check_demo_allowed,
    is_loopback_host,
)
from pathcreators.settings import Environment, get_settings

LOCAL_URL = "postgresql+asyncpg://pc:pw@127.0.0.1:5432/pathcreators"
REMOTE_URL = "postgresql+asyncpg://pc:pw@db.example.org:5432/pathcreators"


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.53", "localhost", "LOCALHOST", "::1"])
def test_loopback_hosts(host: str) -> None:
    assert is_loopback_host(host)


@pytest.mark.parametrize("host", [None, "", "db.example.org", "10.0.0.5", "0.0.0.0", "postgres"])  # noqa: S104
def test_other_hosts(host: str | None) -> None:
    assert not is_loopback_host(host)


@pytest.mark.parametrize("environment", [Environment.LOCAL, Environment.TEST])
def test_local_and_test_with_a_loopback_database_may_seed(environment: Environment) -> None:
    check_demo_allowed(environment, make_url(LOCAL_URL))


@pytest.mark.parametrize("environment", [Environment.STAGING, Environment.PRODUCTION])
def test_staging_and_production_are_refused(environment: Environment) -> None:
    with pytest.raises(DemoSeedRefusedError, match=f"in the {environment.value} environment"):
        check_demo_allowed(environment, make_url(LOCAL_URL))


def test_a_database_elsewhere_is_refused_even_locally() -> None:
    with pytest.raises(DemoSeedRefusedError, match="isn't on this computer"):
        check_demo_allowed(Environment.LOCAL, make_url(REMOTE_URL))


@pytest.mark.parametrize(
    ("environment", "url", "says"),
    [
        ("staging", LOCAL_URL, "in the staging environment"),
        ("production", LOCAL_URL, "in the production environment"),
        ("local", REMOTE_URL, "isn't on this computer"),
    ],
)
def test_the_command_refuses_before_writing_anything(
    environment: str,
    url: str,
    says: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Nothing listens on these databases: a refusal must come before any connection.
    monkeypatch.setenv("PATHCREATORS_ENVIRONMENT", environment)
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", url)
    get_settings.cache_clear()
    try:
        assert main(["seed-demo", "--teams", "1"]) == 1
    finally:
        get_settings.cache_clear()
    captured = capsys.readouterr()
    assert says in captured.err
    assert captured.out == ""
