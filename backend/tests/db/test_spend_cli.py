"""``python -m pathcreators.spend``: list and change the cost model's prices (E13.S3)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from pathcreators.settings import get_settings
from pathcreators.spend.cli import main


def _sql(url: str, statement: str, **params: object) -> list[tuple[object, ...]]:
    async def run() -> list[tuple[object, ...]]:
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            result = await conn.execute(text(statement), params)
            rows = [tuple(r) for r in result.fetchall()] if result.returns_rows else []
        await engine.dispose()
        return rows

    return asyncio.run(run())


@pytest.fixture
def cli_db(migrated_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("PATHCREATORS_DATABASE_URL", migrated_database_url)
    get_settings.cache_clear()
    _sql(migrated_database_url, "DELETE FROM spend_prices")
    yield migrated_database_url
    _sql(migrated_database_url, "DELETE FROM spend_prices")
    get_settings.cache_clear()


def test_list_and_set(cli_db: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["list"]) == 0
    listed = capsys.readouterr().out
    assert "ci_usd_per_minute" in listed
    assert "(estimate)" in listed
    assert "(confirmed)" not in listed

    assert (
        main(["set", "ci_usd_per_minute", "0.01", "--confirmed", "--note", "invoice", "--yes"]) == 0
    )
    assert "Set ci_usd_per_minute to 0.01" in capsys.readouterr().out
    assert _sql(cli_db, "SELECT key, value::text, confirmed FROM spend_prices") == [
        ("ci_usd_per_minute", "0.010000", True)
    ]
    audited = _sql(
        cli_db,
        "SELECT actor_type, details->>'to' FROM audit_events"
        " WHERE action = 'spend.price_set' ORDER BY seq DESC LIMIT 1",
    )
    assert audited == [("system", "0.01")]
    assert main(["list"]) == 0
    assert "(confirmed)" in capsys.readouterr().out


def test_unknown_and_out_of_range_prices_are_refused(
    cli_db: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["set", "gold_per_ounce", "1", "--yes"]) == 2
    assert "There is no price called 'gold_per_ounce'" in capsys.readouterr().out
    assert main(["set", "ci_minutes_per_team_day", "1000000"]) == 2  # refused before asking
    assert "Use a value between 0 and 100,000" in capsys.readouterr().out
    assert _sql(cli_db, "SELECT count(*) FROM spend_prices") == [(0,)]


def test_set_shows_what_changes_and_asks_first(
    cli_db: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = iter(["n", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert main(["set", "ci_usd_per_minute", "0.02"]) == 1
    out = capsys.readouterr().out
    assert "Nothing changed." in out
    assert _sql(cli_db, "SELECT count(*) FROM spend_prices") == [(0,)]
    assert main(["set", "ci_usd_per_minute", "0.02"]) == 0
    assert "Set ci_usd_per_minute to 0.02" in capsys.readouterr().out
    assert _sql(cli_db, "SELECT value::text FROM spend_prices") == [("0.020000",)]


def test_the_quota_cli_refuses_a_budget_above_the_cap_minus_fixed_costs(
    cli_db: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from pathcreators.gateway.quota.cli import main as quota_main

    team, event, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ids = {"t": team, "e": event, "u": user}
    _sql(
        cli_db,
        "INSERT INTO users (id, email, display_name) VALUES (:u, :m, 'Lead')",
        u=user,
        m=f"quota-{user.hex[:8]}@example.org",
    )
    _sql(
        cli_db,
        "INSERT INTO events (id, name, timezone, starts_at, ends_at, build_starts_at,"
        " window_opens_at, window_closes_at, max_teams, max_team_size, quota_ai_tokens,"
        " quota_ai_requests, quota_design_requests, spend_cap_usd) VALUES (:e, 'Quota CLI',"
        " 'UTC', now() + interval '2 days', now() + interval '3 days',"
        " now() + interval '2 days 1 hour', now() + interval '2 days',"
        " now() + interval '2 days 5 hours', 10, 6, 1000, 100, 10, 50)",
        e=event,
    )
    _sql(
        cli_db,
        "INSERT INTO teams (id, event_id, name, leader_user_id, status, decided_at)"
        " VALUES (:t, :e, 'Lamplight', :u, 'approved', now())",
        **ids,
    )
    assert quota_main(["ensure", str(team)]) == 0
    capsys.readouterr()
    assert quota_main(["set", str(team), "--budget-usd", "50"]) == 2
    out = capsys.readouterr().out
    assert "The most AI budget this team can have is $4" in out
    assert "spend cap minus its hosting, database and build costs" in out
    assert quota_main(["set", str(team), "--budget-usd", "10"]) == 0
    assert _sql(
        cli_db, "SELECT budget_micros, source FROM team_quotas WHERE team_id = :t", t=team
    ) == [(10_000_000, "manual")]
