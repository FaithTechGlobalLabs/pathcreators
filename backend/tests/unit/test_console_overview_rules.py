"""The console overview's "needs attention" rules and stages (E12.S1), without a database."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pathcreators.console_overview.attention import Attention, AttentionFacts, reasons, urgency
from pathcreators.console_overview.schemas import OverviewStage
from pathcreators.console_overview.service import stage_of
from pathcreators.orchestrator.state.machine import EnvState, PartState
from pathcreators.orchestrator.state.models import DatabaseSizeState

HEALTHY = AttentionFacts(
    team_status="approved",
    window_open=True,
    builders=4,
    environment_state=EnvState.ACTIVE,
    part_states=(PartState.SUCCEEDED, PartState.SUCCEEDED),
    repo_created=True,
    onboarded_builders=4,
    ai_percent_used=40,
    ai_set_up=True,
    deployed_ok=True,
    database_state=DatabaseSizeState.OK,
)


def test_a_healthy_team_needs_nothing() -> None:
    assert reasons(HEALTHY) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"environment_state": EnvState.FAILED}, Attention.PROVISIONING_FAILED),
        ({"part_states": (PartState.SUCCEEDED, PartState.FAILED)}, Attention.PROVISIONING_FAILED),
        ({"repo_problem": True}, Attention.REPO_PROBLEM),
        ({"ai_percent_used": 80}, Attention.BUDGET_HIGH),
        ({"ai_percent_used": 100}, Attention.BUDGET_HIGH),
        ({"database_state": DatabaseSizeState.NEAR_LIMIT}, Attention.DATABASE_NEAR_LIMIT),
        ({"database_state": DatabaseSizeState.READ_ONLY}, Attention.DATABASE_NEAR_LIMIT),
        ({"database_state": DatabaseSizeState.STOPPED}, Attention.DATABASE_NEAR_LIMIT),
        ({"help_open": 1}, Attention.HELP_OPEN),
        ({"usernames_missing": 1}, Attention.USERNAMES_MISSING),
        ({"usernames_unverified": 2}, Attention.USERNAMES_MISSING),
        ({"invites_failed": 1}, Attention.INVITES_FAILED),
        ({"invites_pending_stale": 1}, Attention.INVITES_PENDING),
        ({"repo_created": False}, Attention.NO_REPO),
        ({"onboarded_builders": 3}, Attention.BUILDERS_NOT_ONBOARDED),
        ({"deployed_ok": False}, Attention.NO_DEPLOY),
        ({"last_deploy_failed": True}, Attention.DEPLOY_FAILED),
    ],
)
def test_each_rule_flags_its_reason_alone(change: dict[str, object], expected: Attention) -> None:
    assert reasons(replace(HEALTHY, **change)) == [expected]  # type: ignore[arg-type]


def test_below_the_thresholds_nothing_is_flagged() -> None:
    assert reasons(replace(HEALTHY, ai_percent_used=79)) == []
    assert reasons(replace(HEALTHY, database_state=DatabaseSizeState.CLEANUP)) == []
    # A quota not set up yet reads 0 %: never "budget high".
    assert reasons(replace(HEALTHY, ai_set_up=False, ai_percent_used=0)) == []


def test_before_the_window_opens_no_repo_deploy_or_sign_in_is_expected() -> None:
    early = replace(
        HEALTHY, window_open=False, repo_created=False, onboarded_builders=0, deployed_ok=False
    )
    assert reasons(early) == []


def test_reasons_come_most_urgent_first() -> None:
    many = replace(
        HEALTHY,
        deployed_ok=False,
        help_open=1,
        environment_state=EnvState.FAILED,
        repo_problem=True,
    )
    assert reasons(many) == [
        Attention.PROVISIONING_FAILED,
        Attention.REPO_PROBLEM,
        Attention.HELP_OPEN,
        Attention.NO_DEPLOY,
    ]


def test_a_pending_team_waits_for_approval_and_its_usernames() -> None:
    pending = AttentionFacts(team_status="pending", window_open=True, builders=3)
    assert reasons(pending) == [Attention.AWAITING_APPROVAL]
    assert reasons(replace(pending, usernames_missing=1, help_open=1)) == [
        Attention.HELP_OPEN,
        Attention.AWAITING_APPROVAL,
        Attention.USERNAMES_MISSING,
    ]


def test_a_rejected_team_only_needs_attention_for_help() -> None:
    rejected = replace(
        HEALTHY,
        team_status="rejected",
        usernames_missing=2,
        environment_state=None,
        repo_created=False,
        deployed_ok=False,
        onboarded_builders=0,
    )
    assert reasons(rejected) == []
    assert reasons(replace(rejected, help_open=1)) == [Attention.HELP_OPEN]


@pytest.mark.parametrize(
    ("team_status", "env", "stage"),
    [
        ("pending", None, OverviewStage.AWAITING_APPROVAL),
        ("rejected", None, OverviewStage.REJECTED),
        ("approved", None, OverviewStage.SETTING_UP),
        ("approved", EnvState.PROVISIONING, OverviewStage.SETTING_UP),
        ("approved", EnvState.FAILED, OverviewStage.FAILED),
        ("approved", EnvState.CREATING_REPO, OverviewStage.AWAITING_REPO),
        ("approved", EnvState.READY, OverviewStage.READY),
        ("approved", EnvState.ACTIVE, OverviewStage.ACTIVE),
        ("approved", EnvState.ARCHIVED, OverviewStage.CLOSED),
        ("approved", EnvState.REMOVING, OverviewStage.REMOVING),
    ],
)
def test_stages(team_status: str, env: EnvState | None, stage: OverviewStage) -> None:
    assert stage_of(team_status, env) == stage


def test_every_environment_state_has_a_stage() -> None:
    for state in EnvState:
        assert isinstance(stage_of("approved", state), OverviewStage)


@pytest.mark.parametrize("state", [EnvState.CLOSED, EnvState.ARCHIVED])
def test_a_closed_environment_is_past_the_window_rules(state: EnvState) -> None:
    done = replace(
        HEALTHY,
        environment_state=state,
        repo_created=False,
        onboarded_builders=0,
        deployed_ok=False,
    )
    assert reasons(done) == []
    # Real problems still show.
    assert reasons(replace(done, last_deploy_failed=True)) == [Attention.DEPLOY_FAILED]


def test_urgency_sorts_by_the_most_urgent_reason_then_by_count() -> None:
    teams = {
        "many small": [Attention.NO_REPO, Attention.NO_DEPLOY, Attention.DEPLOY_FAILED],
        "one urgent": [Attention.PROVISIONING_FAILED],
        "urgent and more": [Attention.PROVISIONING_FAILED, Attention.NO_DEPLOY],
        "on track": [],
        "help": [Attention.HELP_OPEN],
    }
    ordered = sorted(teams, key=lambda name: urgency(teams[name]))
    assert ordered == ["urgent and more", "one urgent", "help", "many small", "on track"]
