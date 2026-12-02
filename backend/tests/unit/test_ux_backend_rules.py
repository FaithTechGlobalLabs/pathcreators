"""The pure rules behind the X-10 APIs: initials, avatars, the intake's "step N of M", the one
next action per team, and event counts as the API words them."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from pathcreators.domain.events.counts import EventCounts
from pathcreators.domain.events.schemas import EventCountsOut
from pathcreators.domain.intake.devices import load_matrix
from pathcreators.domain.intake.service import IntakeStatus
from pathcreators.domain.teams.mine import EventPhase, MyIntake, my_intake, next_action, phase_of
from pathcreators.domain.teams.service import github_avatar_url, initials_of

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
TEAM = uuid.UUID("00000000-0000-0000-0000-0000000000aa")


def event(starts_in: timedelta, *, ai_closes_after: timedelta = timedelta(hours=6)) -> Any:
    starts = NOW + starts_in
    return SimpleNamespace(
        starts_at=starts,
        ends_at=starts + timedelta(hours=6),
        window_opens_at=starts - timedelta(hours=1),
        window_closes_at=starts + ai_closes_after,
    )


def intake(**answers: Any) -> Any:
    base: dict[str, Any] = {
        "skill_level": None,
        "roles": [],
        "device_os": None,
        "github_username": None,
        "needs": None,
    }
    return SimpleNamespace(**{**base, **answers})


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Lena Leader", "LL"),
        ("maya", "M"),
        ("  daniel  de la cruz ", "DC"),
        ("Ñora Østby", "ÑØ"),
        ("(Sam) Manager", "SM"),
        ("---", "?"),
        ("", "?"),
    ],
)
def test_initials(name: str, expected: str) -> None:
    assert initials_of(name) == expected


def test_avatar_only_for_a_username() -> None:
    assert github_avatar_url("daniel-pcdemo-x9") == "https://github.com/daniel-pcdemo-x9.png"
    assert github_avatar_url(None) is None
    assert github_avatar_url("") is None


def test_phase_follows_the_event_times() -> None:
    assert phase_of(event(timedelta(hours=1)), NOW) is EventPhase.UPCOMING
    assert phase_of(event(timedelta(hours=-1)), NOW) is EventPhase.LIVE
    assert phase_of(event(timedelta(hours=-6)), NOW) is EventPhase.PAST


def test_phase_is_the_one_rule_ai_access_never_starts_or_ends_the_event() -> None:
    """The web app's ``eventPhase`` (lib/status-labels.ts) is the same rule."""
    # AI access open early for set-up: still upcoming.
    assert phase_of(event(timedelta(minutes=30)), NOW) is EventPhase.UPCOMING
    # AI access closed early: still live until the event's end.
    closed_early = event(timedelta(hours=-3), ai_closes_after=timedelta(hours=1))
    assert phase_of(closed_early, NOW) is EventPhase.LIVE
    # AI access extended past the end: live until it closes, then past.
    extended = event(timedelta(hours=-7), ai_closes_after=timedelta(hours=8))
    assert phase_of(extended, NOW) is EventPhase.LIVE
    assert phase_of(extended, NOW + timedelta(hours=1)) is EventPhase.PAST


def mine(answers: Any, *, builder: bool, status: str = "pending", starts: int = 24) -> MyIntake:
    return my_intake(
        answers,
        is_builder=builder,
        matrix=load_matrix(),
        team_status=status,
        event=event(timedelta(hours=starts)),
        now=NOW,
    )


def test_intake_steps_count_required_answers_only() -> None:
    nothing = mine(None, builder=False)
    assert (nothing.status, nothing.step, nothing.steps) == (IntakeStatus.NOT_STARTED, 1, 2)
    assert nothing.next_field == "skill_level"
    assert nothing.editable

    half = mine(intake(skill_level="some_experience"), builder=True)
    assert (half.status, half.step, half.steps, half.next_field) == (
        IntakeStatus.IN_PROGRESS,
        2,
        4,
        "roles",
    )

    done = mine(intake(skill_level="experienced", roles=["design"]), builder=False)
    assert (done.status, done.step, done.steps, done.next_field) == (
        IntakeStatus.COMPLETE,
        2,
        2,
        None,
    )

    # Support needs alone start the intake but answer nothing required.
    needs_only = mine(intake(needs="large text"), builder=False)
    assert (needs_only.status, needs_only.step) == (IntakeStatus.IN_PROGRESS, 1)


def test_a_device_that_left_the_matrix_is_one_more_step_for_a_participant() -> None:
    answers = intake(skill_level="experienced", roles=["design"], device_os="gone-os")
    got = mine(answers, builder=False)
    assert (got.status, got.step, got.steps, got.next_field) == (
        IntakeStatus.IN_PROGRESS,
        3,
        3,
        "device_os",
    )


def test_intake_closes_with_the_event_or_a_withdrawal() -> None:
    assert not mine(None, builder=False, starts=-1).editable
    assert not mine(None, builder=False, status="withdrawn").editable
    assert mine(None, builder=False, status="rejected").editable


def action(
    *,
    status: str = "approved",
    phase: EventPhase = EventPhase.UPCOMING,
    leader: bool = False,
    builder: bool = False,
    intake_status: IntakeStatus = IntakeStatus.COMPLETE,
    editable: bool = True,
    signed_in: bool = False,
) -> tuple[str, str, str]:
    got = next_action(
        team_id=TEAM,
        team_status=status,
        phase=phase,
        is_leader=leader,
        is_builder=builder,
        intake=MyIntake(intake_status, 2, 4, None, editable),
        signed_in=signed_in,
    )
    return got.kind, got.label, got.href


def test_next_action_most_pressing_first() -> None:
    team = f"/teams/{TEAM}"
    assert action(status="withdrawn")[0] == "view_team"
    assert action(phase=EventPhase.PAST, intake_status=IntakeStatus.NOT_STARTED)[0] == "view_team"
    assert action(status="rejected", leader=True) == (
        "see_decision",
        "See why your team wasn't approved",
        f"{team}#approval",
    )
    assert action(status="rejected")[0] == "view_team"
    assert action(status="pending", intake_status=IntakeStatus.NOT_STARTED) == (
        "start_intake",
        "Start your intake",
        f"{team}/intake",
    )
    assert action(status="pending", intake_status=IntakeStatus.IN_PROGRESS) == (
        "continue_intake",
        "Finish your intake (step 2 of 4)",
        f"{team}/intake",
    )
    assert action(status="pending") == (
        "await_approval",
        "Waiting for approval",
        f"{team}#approval",
    )
    assert action() == ("get_ready", "Get ready for the event", team)
    # Live: the intake can't change any more, so it never blocks the next step.
    live = {"phase": EventPhase.LIVE, "intake_status": IntakeStatus.IN_PROGRESS, "editable": False}
    assert action(builder=True, **live) == (  # type: ignore[arg-type]
        "connect_creator",
        "Connect Creator on your laptop",
        f"{team}#install-claude",
    )
    assert action(builder=True, signed_in=True, **live)[0] == "open_team"  # type: ignore[arg-type]
    assert action(**live) == ("open_team", "Open your team page", team)  # type: ignore[arg-type]


def test_event_counts_words() -> None:
    counts = EventCounts(members=7, builders=3, help_open=2, help_in_progress=1)
    counts.teams.update(pending=2, approved=3, withdrawn=1)
    out = EventCountsOut.of(counts)
    assert out.teams.model_dump() == {"pending": 2, "approved": 3, "rejected": 0, "withdrawn": 1}
    assert (out.members, out.builders) == (7, 3)
    assert out.attention.model_dump() == {
        "pending_approvals": 2,
        "open_help_requests": 3,
        "unassigned_help_requests": 2,
        "total": 5,
    }
