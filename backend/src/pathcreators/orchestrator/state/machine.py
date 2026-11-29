"""The TeamEnvironment state machine (requirements-v2 §6.2).

::

    [*] --> Approved: team approved
    Approved --> Provisioning: orchestrator starts
    Provisioning --> AwaitingRepo: namespace + DB + quotas created
    Provisioning --> Failed: any step fails
    AwaitingRepo --> CreatingRepo: leader clicks "Create repository"
    CreatingRepo --> Ready: repo created, pipeline wired, members invited
    CreatingRepo --> Failed: GitHub step fails
    Failed --> Provisioning: retry (auto or manual)
    Ready --> Active: event window opens
    Active --> Closed: event window ends (gateway access off)
    Closed --> Archived: close policy applied (D-10)

Extension (E07.S1, coordinator decision): a team that is **withdrawn or rejected before the
event** gives its environment back. ``Removing`` is entered from any pre-event state; when the
namespace and database are gone the row is deleted (the audit log keeps the history). If the
team is approved again while it is being removed, it goes back to ``Approved`` and is
provisioned again. After the event starts (``Active`` onwards) teardown is the close policy's
job (E13), never this.

    Approved/Provisioning/AwaitingRepo/CreatingRepo/Ready/Failed --> Removing
    Removing --> Approved: approved again mid-removal

Extension (E13.S2): the event's close reaches every environment, wherever it stands. Nothing
moves environments to ``Active`` yet, so most are ``Ready`` at the close, and some never got
that far (a repository nobody asked for, a part that gave up). Every one of them goes to
``Closed``, where provisioning stops for good and the close policy (D-10,
``framework/close.py``) applies its steps; when every step is done the environment is
``Archived``. A ``Removing`` environment finishes its removal instead.

    Approved/Provisioning/AwaitingRepo/CreatingRepo/Ready/Active/Failed --> Closed

The environment's state is the summary a person reads. Each *part* (namespace, database,
later quotas and repo) has its own state underneath (``PartState``), so the console can show
which part is stuck and retry or re-provision just that one (PROV-01, PROV-03).

``transition`` is the only way the orchestrator changes ``TeamEnvironment.state``; anything
else is a programming error and raises ``InvalidTransitionError``.
"""

from __future__ import annotations

from enum import StrEnum


class EnvState(StrEnum):
    APPROVED = "approved"
    PROVISIONING = "provisioning"
    AWAITING_REPO = "awaiting_repo"
    CREATING_REPO = "creating_repo"
    READY = "ready"
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"
    FAILED = "failed"
    REMOVING = "removing"


_R = EnvState.REMOVING
_C = EnvState.CLOSED
TRANSITIONS: dict[EnvState, frozenset[EnvState]] = {
    EnvState.APPROVED: frozenset({EnvState.PROVISIONING, _R, _C}),
    EnvState.PROVISIONING: frozenset({EnvState.AWAITING_REPO, EnvState.FAILED, _R, _C}),
    EnvState.AWAITING_REPO: frozenset({EnvState.CREATING_REPO, _R, _C}),
    EnvState.CREATING_REPO: frozenset({EnvState.READY, EnvState.FAILED, _R, _C}),
    EnvState.FAILED: frozenset({EnvState.PROVISIONING, _R, _C}),
    EnvState.READY: frozenset({EnvState.ACTIVE, _R, _C}),
    EnvState.ACTIVE: frozenset({EnvState.CLOSED}),
    EnvState.CLOSED: frozenset({EnvState.ARCHIVED}),
    EnvState.ARCHIVED: frozenset(),
    EnvState.REMOVING: frozenset({EnvState.APPROVED}),
}

REMOVABLE_STATES: frozenset[EnvState] = frozenset(s for s, t in TRANSITIONS.items() if _R in t)
"""Pre-event states from which a withdrawn or rejected team's environment is removed."""

CLOSABLE_STATES: frozenset[EnvState] = frozenset(s for s, t in TRANSITIONS.items() if _C in t)
"""States from which the event's close moves an environment to ``Closed`` (E13.S2)."""

CLOSED_STATES: frozenset[EnvState] = frozenset({EnvState.CLOSED, EnvState.ARCHIVED})
"""After the close: never provisioned again; the close policy owns what is left."""

PROVISIONED_STATES: frozenset[EnvState] = frozenset(
    {
        EnvState.AWAITING_REPO,
        EnvState.CREATING_REPO,
        EnvState.READY,
        EnvState.ACTIVE,
    }
)
"""States in which every provisioning part has succeeded at least once. Re-provisioning a
single part here leaves the environment's state alone (the diagram has no way back), and the
part's own state shows the progress."""

STATE_LABELS: dict[EnvState, str] = {
    EnvState.APPROVED: "Approved",
    EnvState.PROVISIONING: "Setting up",
    EnvState.AWAITING_REPO: "Waiting for the repository",
    EnvState.CREATING_REPO: "Creating the repository",
    EnvState.READY: "Ready",
    EnvState.ACTIVE: "Active",
    EnvState.CLOSED: "Closed",
    EnvState.ARCHIVED: "Archived",
    EnvState.FAILED: "Needs attention",
    EnvState.REMOVING: "Being removed",
}


class PartState(StrEnum):
    PENDING = "pending"
    """Not started yet, or queued again (retry, re-provision)."""
    IN_PROGRESS = "in_progress"
    RETRYING = "retrying"
    """The last attempt failed; another one is scheduled (``next_attempt_at``)."""
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    """Gave up after the automatic retries (PROV-02). Waits for a person."""


class InvalidTransitionError(RuntimeError):
    def __init__(self, current: EnvState, target: EnvState) -> None:
        super().__init__(f"a team environment cannot go from {current} to {target}")
        self.current = current
        self.target = target


def can_transition(current: EnvState, target: EnvState) -> bool:
    return target in TRANSITIONS[current]


def check_transition(current: EnvState | str, target: EnvState | str) -> EnvState:
    """Return ``target`` as an ``EnvState`` if §6.2 allows the move, else raise."""
    cur, tgt = EnvState(current), EnvState(target)
    if not can_transition(cur, tgt):
        raise InvalidTransitionError(cur, tgt)
    return tgt


def summarise(
    current: EnvState,
    parts: dict[str, PartState],
    requested: frozenset[str] | set[str] = frozenset(),
) -> EnvState:
    """The state the environment should be in, given its parts.

    ``requested`` names the team-requested parts (the repository): they have a row only once
    the team asked for them. While provisioning (``APPROVED`` / ``PROVISIONING`` /
    ``FAILED``):

    * any part gave up: ``FAILED``;
    * every provisioned part succeeded: ``AWAITING_REPO`` if nothing was requested yet,
      ``READY`` if every requested part succeeded too, otherwise ``CREATING_REPO``;
    * otherwise ``PROVISIONING``.

    In ``CREATING_REPO`` the requested parts decide: all succeeded is ``READY``, one gave up is
    ``FAILED``. Elsewhere the parts don't move the environment (see ``PROVISIONED_STATES``), so
    ``current`` is returned unchanged.
    """
    wanted = {k: v for k, v in parts.items() if k in requested}
    provisioned = {k: v for k, v in parts.items() if k not in requested}
    if current is EnvState.CREATING_REPO:
        if any(p is PartState.FAILED for p in parts.values()):
            return EnvState.FAILED
        if wanted and all(p is PartState.SUCCEEDED for p in wanted.values()):
            return EnvState.READY
        return current
    if current not in (EnvState.APPROVED, EnvState.PROVISIONING, EnvState.FAILED):
        return current
    if any(p is PartState.FAILED for p in parts.values()):
        return EnvState.FAILED
    if provisioned and all(p is PartState.SUCCEEDED for p in provisioned.values()):
        if not wanted:
            return EnvState.AWAITING_REPO
        if all(p is PartState.SUCCEEDED for p in wanted.values()):
            return EnvState.READY
        return EnvState.CREATING_REPO
    return EnvState.PROVISIONING


def path_to(current: EnvState, target: EnvState) -> list[EnvState]:
    """The states to pass through from ``current`` to ``target`` (shortest path), or raise.

    Used by the engine so that, for example, an ``APPROVED`` environment whose parts all
    succeed on the first run is recorded as ``PROVISIONING`` then ``AWAITING_REPO``.
    """
    if current == target:
        return []
    frontier: list[list[EnvState]] = [[current]]
    seen = {current}
    while frontier:
        path = frontier.pop(0)
        for nxt in sorted(TRANSITIONS[path[-1]]):
            if nxt in seen:
                continue
            if nxt == target:
                return [*path[1:], nxt]
            seen.add(nxt)
            frontier.append([*path, nxt])
    raise InvalidTransitionError(current, target)
