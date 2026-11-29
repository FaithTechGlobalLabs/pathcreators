"""Privacy (E14.S5) without a database: settings, the registry, the job, the CLI's parsing."""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from pathcreators.domain import audit
from pathcreators.jobs import job_registry, load_jobs
from pathcreators.privacy import cli
from pathcreators.privacy.erasure import KEEP_POINTING, _user_references
from pathcreators.privacy.registry import (
    DuplicateNameError,
    RetentionPolicy,
    _Registry,
    load_personal_data,
    personal_data_source,
    policies,
)
from pathcreators.privacy.settings import PrivacySettings


def test_defaults_follow_the_requirements() -> None:
    settings = PrivacySettings()
    assert settings.privacy_intake_needs_days == 0  # preparation is over when the event ends
    assert settings.privacy_intake_days == 30  # D-10: transfer offer and team DB, 30 days
    assert settings.privacy_retention_interval_seconds == 3600


@pytest.mark.parametrize("seconds", [60, 600, 3600, 7200, 86_400])
def test_the_interval_divides_an_hour_or_a_day(seconds: int) -> None:
    assert PrivacySettings(privacy_retention_interval_seconds=seconds)


@pytest.mark.parametrize("seconds", [59, 7000, 90_000])
def test_other_intervals_are_refused(seconds: int) -> None:
    with pytest.raises(ValidationError):
        PrivacySettings(privacy_retention_interval_seconds=seconds)


def test_the_platform_policies_are_registered() -> None:
    load_personal_data()
    names = {p.name: p for p in policies.all()}
    assert {
        "intake.needs",
        "intake.answers",
        "teams.email_invites",
        "outbox.events",
        "github.webhook_deliveries",
        "github.stuck_removals",
        "audit.erased_details",
        "auth.sessions",
    } <= set(names)
    assert names["auth.sessions"].scheduled is False  # auth.purge_expired schedules it
    assert names["auth.sessions"].dry_run_safe is False  # purge_expired commits


async def _policy(db: AsyncSession, now: datetime) -> int:
    return 0


async def _other(db: AsyncSession, now: datetime) -> int:
    return 1


def test_two_policies_cannot_share_a_name() -> None:
    registry: _Registry[RetentionPolicy] = _Registry("retention policy")
    registry.add(RetentionPolicy("x", "d", _policy))
    registry.add(RetentionPolicy("x", "d", _policy))  # importing a module twice is fine
    with pytest.raises(DuplicateNameError):
        registry.add(RetentionPolicy("x", "d", _other))


def test_a_source_needs_export_or_erase() -> None:
    with pytest.raises(ValueError, match="export, erase or both"):
        personal_data_source("nothing")


def test_the_worker_runs_retention_hourly() -> None:
    load_jobs(force=True)
    spec = {s.name: s for s in job_registry.specs()}["privacy.retention"]
    assert spec.every == 3600
    assert spec.retry is not None


def test_deletion_knows_every_reference_to_a_user() -> None:
    """A new table with a foreign key to users is handled by its ON DELETE; only RESTRICT ones
    (and the documented keep list) move to the placeholder."""
    found = {(t.name, c.name): action for t, c, action in _user_references()}
    assert found[("teams", "leader_user_id")] == "RESTRICT"
    assert found[("memberships", "user_id")] == "CASCADE"
    assert found[("auth_sessions", "user_id")] == "CASCADE"
    assert found[("events", "created_by_user_id")] == "SET NULL"
    for key in KEEP_POINTING:
        assert key in found


def test_audit_details_of_a_deletion_survive_the_cleaner() -> None:
    counts = {
        "initiated_by": "self",
        "memberships_left": 1,
        "builder_tokens": 1,
        "invites": 1,
        "sign_in_emails": 1,
        "domain_events": 1,
        "other:usage": 1,
    }
    assert audit.clean_details(counts) == counts


def test_the_command_needs_an_address(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["export"])
    assert "--email" in capsys.readouterr().err
