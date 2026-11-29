"""When a team "needs attention" on the console overview (E12.S1, OPS-01).

A team needs attention when at least one of these rules holds. Each rule is a reason code the
web app words; a team carries every reason that applies, most urgent first (the order below).

=========================  ============================================================  =========
Reason                     Holds when                                                    Teams
=========================  ============================================================  =========
``provisioning_failed``    the environment is ``failed``, or any part of it is           approved
                           ``failed`` (gave up after its automatic retries, PROV-02)
``repo_problem``           the repository's last membership sync failed, or an earlier   approved
                           attempt left a repository under another name
``budget_high``            the AI quota is at 80 % or more of its closest limit          approved
                           (budget, spend cap, tokens or requests; ``NEAR_LIMIT_PERCENT``)
``database_near_limit``    the team database is at 80 % of its size limit or beyond      approved
                           (near limit, read-only or stopped; DATA-03)
``help_open``              a help request is open or in progress                         any
``awaiting_approval``      the team is waiting for a manager's approval                  pending
``usernames_missing``      a builder has no GitHub username, or a builder's username     pending,
                           isn't confirmed by GitHub (they can't be invited)             approved
``invites_failed``         a repository invitation failed, expired, or its account is    approved
                           gone, or taking access away failed
``invites_pending``        a repository invitation has been open for more than           approved
                           ``INVITE_STALE_AFTER`` (24 hours)
``no_repo``                the AI window is open now and the team has no repository yet  approved
``builders_not_onboarded`` the AI window is open now and a builder hasn't signed in with approved
                           Creator yet
``no_deploy``              the AI window is open now and the app has never deployed      approved
                           successfully
``deploy_failed``          the latest deploy failed                                      approved
=========================  ============================================================  =========

"Open now" means ``window_opens_at <= now < window_closes_at``: once the window has closed, or the
team's environment is closed or archived, nothing is expected of the team any more, so the three
window rules stop applying.

Rejected teams only ever need attention for an open help request: the decision is made, and
nothing else is expected of them. Withdrawn teams are not on the overview. An unfinished intake
alone is not a reason (the "Who is coming" section chases those); a missing username is,
because it blocks the repository invitation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from pathcreators.domain.teams.models import TeamStatus
from pathcreators.gateway.quota.views import NEAR_LIMIT_PERCENT
from pathcreators.orchestrator.state.machine import EnvState, PartState
from pathcreators.orchestrator.state.models import DatabaseSizeState

INVITE_STALE_AFTER = timedelta(hours=24)
BUDGET_ATTENTION_PERCENT = NEAR_LIMIT_PERCENT
DATABASE_ATTENTION_STATES = frozenset(
    {DatabaseSizeState.NEAR_LIMIT, DatabaseSizeState.READ_ONLY, DatabaseSizeState.STOPPED}
)

WINDOW_OVER_STATES = frozenset({EnvState.CLOSED, EnvState.ARCHIVED})
"""Environment states in which the build is over for the team, whatever the clock says."""


class Attention(StrEnum):
    """Why a team needs attention, most urgent first (see the module docstring)."""

    PROVISIONING_FAILED = "provisioning_failed"
    REPO_PROBLEM = "repo_problem"
    BUDGET_HIGH = "budget_high"
    DATABASE_NEAR_LIMIT = "database_near_limit"
    HELP_OPEN = "help_open"
    AWAITING_APPROVAL = "awaiting_approval"
    USERNAMES_MISSING = "usernames_missing"
    INVITES_FAILED = "invites_failed"
    INVITES_PENDING = "invites_pending"
    NO_REPO = "no_repo"
    BUILDERS_NOT_ONBOARDED = "builders_not_onboarded"
    NO_DEPLOY = "no_deploy"
    DEPLOY_FAILED = "deploy_failed"


@dataclass(frozen=True)
class AttentionFacts:
    """What the rules look at, for one team."""

    team_status: str
    window_open: bool
    """The AI window is open now (opened, and not yet closed)."""
    builders: int = 0
    usernames_missing: int = 0
    usernames_unverified: int = 0
    environment_state: EnvState | None = None
    part_states: tuple[PartState, ...] = ()
    repo_created: bool = False
    repo_problem: bool = False
    invites_pending_stale: int = 0
    invites_failed: int = 0
    onboarded_builders: int = 0
    ai_percent_used: int = 0
    ai_set_up: bool = False
    deployed_ok: bool = False
    last_deploy_failed: bool = False
    help_open: int = 0
    database_state: DatabaseSizeState | None = None


ATTENTION_RANK = {a: i for i, a in enumerate(Attention)}


def urgency(attention: list[Attention]) -> tuple[int, int]:
    """Sort key, most urgent team first: its most urgent reason's place in ``Attention``, then
    more reasons before fewer. Teams with none come last. The web app sorts the same way."""
    if not attention:
        return (len(ATTENTION_RANK), 0)
    return (min(ATTENTION_RANK[a] for a in attention), -len(attention))


def reasons(f: AttentionFacts) -> list[Attention]:
    """Every rule that holds for the team, in ``Attention`` order."""
    found: set[Attention] = set()
    if f.help_open > 0:
        found.add(Attention.HELP_OPEN)
    if f.team_status == TeamStatus.PENDING.value:
        found.add(Attention.AWAITING_APPROVAL)
    if f.team_status in (TeamStatus.PENDING.value, TeamStatus.APPROVED.value) and (
        f.usernames_missing > 0 or f.usernames_unverified > 0
    ):
        found.add(Attention.USERNAMES_MISSING)
    if f.team_status == TeamStatus.APPROVED.value:
        found.update(_approved(f))
    return [a for a in Attention if a in found]


def _approved(f: AttentionFacts) -> set[Attention]:
    found: set[Attention] = set()
    if f.environment_state == EnvState.FAILED or PartState.FAILED in f.part_states:
        found.add(Attention.PROVISIONING_FAILED)
    if f.repo_problem:
        found.add(Attention.REPO_PROBLEM)
    if f.ai_set_up and f.ai_percent_used >= BUDGET_ATTENTION_PERCENT:
        found.add(Attention.BUDGET_HIGH)
    if f.database_state in DATABASE_ATTENTION_STATES:
        found.add(Attention.DATABASE_NEAR_LIMIT)
    if f.invites_failed > 0:
        found.add(Attention.INVITES_FAILED)
    if f.invites_pending_stale > 0:
        found.add(Attention.INVITES_PENDING)
    if f.last_deploy_failed:
        found.add(Attention.DEPLOY_FAILED)
    if f.window_open and f.environment_state not in WINDOW_OVER_STATES:
        if not f.repo_created:
            found.add(Attention.NO_REPO)
        if f.onboarded_builders < f.builders:
            found.add(Attention.BUILDERS_NOT_ONBOARDED)
        if not f.deployed_ok:
            found.add(Attention.NO_DEPLOY)
    return found
