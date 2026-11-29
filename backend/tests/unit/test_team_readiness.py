"""The readiness checklist's rules, without a database (E11.S1). The stages a team really goes
through are walked on a database in ``tests/db/test_team_readiness.py``."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

import pytest

from pathcreators.domain.intake.github import GitHubState
from pathcreators.domain.intake.service import IntakeStatus
from pathcreators.team_readiness.service import Facts, checklist, environment_of

READY = Facts(
    team_status="approved",
    is_builder=True,
    is_leader=False,
    intake=IntakeStatus.COMPLETE,
    github=GitHubState.VERIFIED,
    environment_state="ready",
    stage="ready",
    my_invite="accepted",
    signed_in=True,
    deploy_state="live",
    ever_live=True,
)


def item(facts: Facts, key: str) -> tuple[str, str]:
    out = checklist(uuid.uuid4(), facts)
    [found] = [i for i in out.items if i.key == key]
    return found.status, found.reason


def test_everything_done_has_no_next_step() -> None:
    out = checklist(uuid.uuid4(), READY)
    assert (out.done, out.total, out.next_step) == (6, 6, None)
    participant = checklist(uuid.uuid4(), replace(READY, is_builder=False))
    assert [i.key for i in participant.items] == ["intake", "repository", "deploy"]


@pytest.mark.parametrize(
    ("invite", "expected"),
    [
        ("pending", ("todo", "pending")),
        ("expired", ("todo", "expired")),
        ("failed", ("problem", "failed")),
        ("removed_on_github", ("problem", "removed_on_github")),
        ("account_gone", ("problem", "account_gone")),
        ("not_invited", ("waiting", "not_invited")),
        ("removing", ("waiting", "removing")),
        ("no_username", ("waiting", "needs_github")),
        ("username_unconfirmed", ("waiting", "needs_github")),
        (None, ("waiting", "needs_github")),
    ],
)
def test_invitation_states(invite: Any, expected: tuple[str, str]) -> None:
    assert item(replace(READY, my_invite=invite), "invite") == expected


def test_the_next_step_is_the_first_thing_you_can_do() -> None:
    facts = replace(
        READY,
        intake=IntakeStatus.IN_PROGRESS,
        my_invite="pending",
        signed_in=False,
        ever_live=False,
        deploy_state="never_deployed",
    )
    assert checklist(uuid.uuid4(), facts).next_step == "intake"
    facts = replace(facts, intake=IntakeStatus.COMPLETE)
    assert checklist(uuid.uuid4(), facts).next_step == "invite"


def test_deploy_waits_for_the_repository_and_the_address() -> None:
    base = replace(READY, ever_live=False)
    assert item(replace(base, stage="creating", deploy_state="no_address"), "deploy") == (
        "waiting",
        "no_repository",
    )
    assert item(replace(base, deploy_state="no_address"), "deploy") == ("waiting", "no_address")
    assert item(replace(base, team_status="rejected"), "deploy") == ("waiting", "not_approved")


@pytest.mark.parametrize(
    ("team", "env", "expected"),
    [
        ("pending", None, "not_approved"),
        ("rejected", None, "not_approved"),
        ("withdrawn", "removing", "closed"),
        ("approved", None, "waiting"),
        ("approved", "approved", "waiting"),
        ("approved", "provisioning", "setting_up"),
        ("approved", "awaiting_repo", "ready"),
        ("approved", "active", "ready"),
        ("approved", "failed", "problem"),
        ("approved", "closed", "closed"),
    ],
)
def test_environment(team: str, env: str | None, expected: str) -> None:
    assert environment_of(team, env) == expected


def test_after_the_event_nothing_is_left_to_do() -> None:
    facts = replace(
        READY,
        intake=IntakeStatus.IN_PROGRESS,
        my_invite="pending",
        ever_live=False,
        deploy_state="failed",
        event_over=True,
    )
    out = checklist(uuid.uuid4(), facts)
    assert out.environment == "closed"
    assert out.next_step is None
    assert {i.key: (i.status, i.reason) for i in out.items} == {
        "intake": ("waiting", "event_ended"),
        "github": ("done", "verified"),
        "repository": ("done", "ready"),
        "invite": ("waiting", "event_ended"),
        "creator": ("done", "signed_in"),
        "deploy": ("waiting", "event_ended"),
    }
    # The hosting space closing (archived) means the same.
    archived = replace(facts, event_over=False, environment_state="archived")
    assert checklist(uuid.uuid4(), archived).next_step is None


@pytest.mark.parametrize("invite", ["expired", "failed", "removed_on_github"])
def test_no_new_invitations_left_means_asking_the_leader(invite: Any) -> None:
    facts = replace(READY, my_invite=invite, can_resend=False)
    assert item(facts, "invite") == ("todo", "resend_limit")
    # Accepting an open invitation needs no new one.
    assert item(replace(facts, my_invite="pending"), "invite") == ("todo", "pending")
