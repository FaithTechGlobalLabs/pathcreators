"""The §6.2 state machine and the names of a team's namespace and database (ADR-005)."""

from __future__ import annotations

import re
import uuid

import pytest

from pathcreators.orchestrator.state.machine import (
    TRANSITIONS,
    EnvState,
    InvalidTransitionError,
    PartState,
    can_transition,
    check_transition,
    path_to,
    summarise,
)
from pathcreators.orchestrator.state.names import slug, team_names

# --- state machine ------------------------------------------------------------------------

DIAGRAM = {
    ("approved", "provisioning"),
    ("provisioning", "awaiting_repo"),
    ("provisioning", "failed"),
    ("awaiting_repo", "creating_repo"),
    ("creating_repo", "ready"),
    ("creating_repo", "failed"),
    ("failed", "provisioning"),
    ("ready", "active"),
    ("active", "closed"),
    ("closed", "archived"),
    # Withdrawn or rejected before the event (E07.S1 extension).
    ("approved", "removing"),
    ("provisioning", "removing"),
    ("awaiting_repo", "removing"),
    ("creating_repo", "removing"),
    ("ready", "removing"),
    ("failed", "removing"),
    ("removing", "approved"),
    # The event's close reaches every environment that isn't being removed (E13.S2).
    ("approved", "closed"),
    ("provisioning", "closed"),
    ("awaiting_repo", "closed"),
    ("creating_repo", "closed"),
    ("ready", "closed"),
    ("failed", "closed"),
}


def test_transitions_are_exactly_the_diagram() -> None:
    got = {(a.value, b.value) for a, targets in TRANSITIONS.items() for b in targets}
    assert got == DIAGRAM


@pytest.mark.parametrize("current", list(EnvState))
@pytest.mark.parametrize("target", list(EnvState))
def test_check_transition_allows_only_diagram_edges(current: EnvState, target: EnvState) -> None:
    allowed = (current.value, target.value) in DIAGRAM
    assert can_transition(current, target) is allowed
    if allowed:
        assert check_transition(current, target) is target
    else:
        with pytest.raises(InvalidTransitionError):
            check_transition(current, target)


def test_archived_is_terminal() -> None:
    assert TRANSITIONS[EnvState.ARCHIVED] == frozenset()


def test_closed_never_goes_back_to_provisioning() -> None:
    from pathcreators.orchestrator.state.machine import CLOSABLE_STATES

    assert TRANSITIONS[EnvState.CLOSED] == frozenset({EnvState.ARCHIVED})
    assert EnvState.REMOVING not in CLOSABLE_STATES
    assert {EnvState.READY, EnvState.ACTIVE, EnvState.FAILED} <= CLOSABLE_STATES
    # The provisioning summary never jumps to Closed by itself.
    assert path_to(EnvState.APPROVED, EnvState.AWAITING_REPO) == [
        EnvState.PROVISIONING,
        EnvState.AWAITING_REPO,
    ]


@pytest.mark.parametrize(
    ("current", "parts", "expected"),
    [
        (EnvState.APPROVED, {"namespace": PartState.PENDING}, EnvState.PROVISIONING),
        (
            EnvState.PROVISIONING,
            {"namespace": PartState.SUCCEEDED, "database": PartState.SUCCEEDED},
            EnvState.AWAITING_REPO,
        ),
        (
            EnvState.PROVISIONING,
            {"namespace": PartState.SUCCEEDED, "database": PartState.RETRYING},
            EnvState.PROVISIONING,
        ),
        (
            EnvState.PROVISIONING,
            {"namespace": PartState.SUCCEEDED, "database": PartState.FAILED},
            EnvState.FAILED,
        ),
        (EnvState.FAILED, {"namespace": PartState.SUCCEEDED}, EnvState.AWAITING_REPO),
        # Once provisioned, a part being re-provisioned (or failing) doesn't move it back.
        (EnvState.AWAITING_REPO, {"database": PartState.FAILED}, EnvState.AWAITING_REPO),
        (EnvState.READY, {"database": PartState.IN_PROGRESS}, EnvState.READY),
    ],
)
def test_summarise(current: EnvState, parts: dict[str, PartState], expected: EnvState) -> None:
    assert summarise(current, parts) is expected


OK, WAIT, BAD = PartState.SUCCEEDED, PartState.PENDING, PartState.FAILED
REQ = frozenset({"repository"})


@pytest.mark.parametrize(
    ("current", "parts", "expected"),
    [
        # Not asked for yet: the repository has no row, the team waits.
        (EnvState.PROVISIONING, {"namespace": OK, "database": OK}, EnvState.AWAITING_REPO),
        # Asked for: CreatingRepo until it succeeds, then Ready; Failed if it gives up.
        (EnvState.CREATING_REPO, {"namespace": OK, "repository": WAIT}, EnvState.CREATING_REPO),
        (EnvState.CREATING_REPO, {"namespace": OK, "repository": OK}, EnvState.READY),
        (EnvState.CREATING_REPO, {"namespace": OK, "repository": BAD}, EnvState.FAILED),
        # Retried after a failure (Failed -> Provisioning): straight on to Ready.
        (EnvState.PROVISIONING, {"namespace": OK, "repository": WAIT}, EnvState.CREATING_REPO),
        (EnvState.PROVISIONING, {"namespace": OK, "repository": OK}, EnvState.READY),
        (EnvState.FAILED, {"namespace": BAD, "repository": OK}, EnvState.FAILED),
        # Ready: a repository sync or re-provision doesn't move it back.
        (EnvState.READY, {"namespace": OK, "repository": BAD}, EnvState.READY),
    ],
)
def test_summarise_with_a_requested_part(
    current: EnvState, parts: dict[str, PartState], expected: EnvState
) -> None:
    assert summarise(current, parts, REQ) is expected


def test_path_goes_through_provisioning() -> None:
    assert path_to(EnvState.APPROVED, EnvState.AWAITING_REPO) == [
        EnvState.PROVISIONING,
        EnvState.AWAITING_REPO,
    ]
    assert path_to(EnvState.FAILED, EnvState.AWAITING_REPO) == [
        EnvState.PROVISIONING,
        EnvState.AWAITING_REPO,
    ]
    assert path_to(EnvState.PROVISIONING, EnvState.PROVISIONING) == []
    with pytest.raises(InvalidTransitionError):
        path_to(EnvState.ARCHIVED, EnvState.PROVISIONING)


# --- names --------------------------------------------------------------------------------

DNS_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
PG_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def test_slug() -> None:
    assert slug("Build Night Beirut") == "build-night"
    assert slug("Café Team #1!") == "cafe-team-1"
    assert slug("🚀🚀") == ""
    assert slug("a---b", 3) == "a-b"
    assert not slug("abcdefghijk-lmnop", 12).endswith("-")


def test_names_are_valid_and_carry_the_team_id() -> None:
    team_id = uuid.uuid4()
    names = team_names(team_id=team_id, event_name="Build Night Beirut", team_name="Lumen")
    assert names.namespace == f"team-build-night-lumen-{team_id.hex}"
    assert names.database == f"t_build_night_lumen_{team_id.hex}"
    assert names.role == names.database
    assert DNS_LABEL.match(names.namespace)
    assert len(names.namespace) <= 63
    assert PG_IDENT.match(names.database)
    assert len(names.database) <= 63


def test_slug_collisions_from_the_spike_get_different_names() -> None:
    # Event "bn1" + team "x-lumen" vs event "bn1-x" + team "lumen" (ADR-005).
    a = team_names(team_id=uuid.uuid4(), event_name="bn1", team_name="x-lumen")
    b = team_names(team_id=uuid.uuid4(), event_name="bn1-x", team_name="lumen")
    assert a.namespace != b.namespace
    assert a.database != b.database


@pytest.mark.parametrize(
    ("event", "team"),
    [("", ""), ("x" * 200, "y" * 200), ("🚀", "Équipe très longue numéro 42"), ("---", "___")],
)
def test_names_always_fit(event: str, team: str) -> None:
    for ns_prefix, db_prefix in (("team-", "t_"), ("pc-e07s1-", "pc_e07s1_")):
        names = team_names(
            team_id=uuid.uuid4(),
            event_name=event,
            team_name=team,
            namespace_prefix=ns_prefix,
            database_prefix=db_prefix,
        )
        assert DNS_LABEL.match(names.namespace), names.namespace
        assert len(names.namespace) <= 63
        assert names.namespace.startswith(ns_prefix)
        assert PG_IDENT.match(names.database), names.database
        assert len(names.database) <= 63
        assert names.database.startswith(db_prefix)


@pytest.mark.parametrize("prefix", ["Team-", "team", "-x-", "x" * 40 + "-"])
def test_bad_namespace_prefix_is_refused(prefix: str) -> None:
    with pytest.raises(ValueError, match="prefix"):
        team_names(team_id=uuid.uuid4(), event_name="e", team_name="t", namespace_prefix=prefix)
