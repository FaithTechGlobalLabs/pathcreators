"""E07.S6 on a real database: repo access follows team membership (GIT-04).

The same world as E07.S2 (``test_team_repository.py``): the fake GitHub over HTTP, the real
githubkit client and its mutation pacer, the real orchestrator jobs. Time is simulated: a
``Timeline`` runs the repository part's periodic jobs at their configured intervals on a fake
clock, and charges every GitHub mutation the production pacer interval (1 s), so "within 5
minutes" is measured, not assumed. Each change is made at the worst moment: right after a
sync run, so it waits a full interval.

The story demo is ``test_demo_join_leave_and_account_change_reach_github_within_5_minutes``.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.domain.intake.models import Intake
from pathcreators.domain.teams.models import MemberRole, Membership
from pathcreators.domain.users.service import find_user_by_email
from pathcreators.integrations.github.client import MUTATING
from pathcreators.orchestrator.framework import PeriodicJob, service
from pathcreators.outbox.models import OutboxEvent
from pathcreators.team_repos import subscribers
from pathcreators.team_repos.models import TeamRepoCollaborator
from pathcreators.team_repos.subscribers import SYNC_JOB
from tests.db._auth_support import AuthHarness
from tests.db._orchestrator_support import Clock, RecordingRunner
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    DANIEL,
    LEADER,
    MAYA,
    auth,
    people,
)
from tests.db.test_team_repository import (  # noqa: F401 - pytest fixtures
    World,
    _no_local_orchestrator,
    accept_invitation,
    audit_actions,
    fake_github,
    gh,
    make_world,
    quiet_outbox,
    wait_for_delivery,
    world,
)
from tests.db.test_teams_api import People, _db, accept, invite, ok, send

BOUND = timedelta(minutes=5)
"""GIT-04: the change reaches GitHub within 5 minutes."""
PRODUCTION_PACER_INTERVAL = 1.0
"""``GitHubAppClient(mutation_interval=...)`` as production builds it."""
ONE_RUN = timedelta(seconds=60 + 10)
"""One ``team_repo_sync_interval_seconds`` plus a few paced mutations."""
NOOR = "noor@example.org"


@dataclass
class Timeline:
    """Simulated time for the repository part's periodic jobs and the GitHub pacer."""

    w: World
    clock: Clock
    jobs: dict[str, PeriodicJob] = field(default_factory=dict)
    due: dict[str, datetime] = field(default_factory=dict)
    mutations: list[tuple[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.w.repo_part.worker.clock = self.clock
        for job in self.w.repo_part.periodic:
            self.jobs[job.name] = job
            self.due[job.name] = self.clock.now + timedelta(seconds=job.every)
        pacer = self.w.github._pacer
        through_pacer = pacer.async_acquire

        @asynccontextmanager
        async def counted(request: httpx.Request) -> AsyncGenerator[None]:
            async with through_pacer(request):
                if request.method in MUTATING:
                    self.mutations.append((request.method, request.url.path))
                    self.clock.advance(PRODUCTION_PACER_INTERVAL)
                yield

        pacer.async_acquire = counted  # type: ignore[method-assign]

    async def until(self, done: Callable[[], Awaitable[bool]], *, since: datetime) -> timedelta:
        """Run the periodic jobs in time order until ``done``; how long it took since the
        change. Fails past the bound."""
        while not await done():
            name = min(self.due, key=lambda n: self.due[n])
            self.clock.now = max(self.clock.now, self.due[name])
            assert self.clock.now - since <= BOUND, f"not done {BOUND} after the change"
            await self.jobs[name].run(self.w.orch)
            self.due[name] = self.clock.now + timedelta(seconds=self.jobs[name].every)
        took = self.clock.now - since
        assert took <= BOUND
        return took

    async def change(self, make: Callable[[], Awaitable[Any]]) -> datetime:
        """Make a change through the API right after a sync run (the worst moment), and let
        the outbox dispatch what it emitted (as the API does after the response)."""
        await self.jobs["team_repos.sync_members"].run(self.w.orch)
        self.due["team_repos.sync_members"] = self.clock.now + timedelta(
            seconds=self.jobs["team_repos.sync_members"].every
        )
        at = self.clock.now
        await make()
        await outbox.drain(await _db(self.w.auth))
        return at


@pytest.fixture
async def ready(world: World) -> World:  # noqa: F811
    """The repository exists and Lena and Maya are invited (E07.S2's state after creation)."""
    created = await world.create()
    assert created.status_code == 200, created.text
    await world.run_job()
    assert (await world.env()).state == "ready"
    return world


def start_timeline(w: World, monkeypatch: pytest.MonkeyPatch) -> Timeline:
    clock = Clock(now=datetime.now(UTC))
    monkeypatch.setattr(subscribers, "clock", clock)  # sync_requested_at on the same clock
    return Timeline(w, clock)


@pytest.fixture
def timeline(ready: World, monkeypatch: pytest.MonkeyPatch) -> Timeline:
    return start_timeline(ready, monkeypatch)


async def invitees(w: World) -> set[str]:
    row = await w.repo_row()
    return {i.invitee for i in w.gh.state.invitations.values() if i.repo == row.full_name}


async def collaborators(w: World) -> set[str]:
    row = await w.repo_row()
    return set(w.gh.state.get_repo(w.gh.org, row.name).collaborators)


async def has_access(w: World, login: str) -> bool:
    """A collaborator, or an open invitation."""
    return login in await collaborators(w) or login in await invitees(w)


async def save_username(w: World, email: str, login: str) -> dict[str, Any]:
    saved: dict[str, Any] = await ok(
        await w.as_(email),
        "PATCH",
        f"/api/intake/teams/{w.team_id}/me",
        {"github_username": login},
    )
    return saved


async def outbox_types(w: World, prefix: str) -> list[str]:
    """The team's domain events of that kind, oldest first."""
    async with (await _db(w.auth)).session() as db:
        return list(
            (
                await db.scalars(
                    select(OutboxEvent.type)
                    .where(OutboxEvent.team_id == uuid.UUID(w.team_id))
                    .where(OutboxEvent.type.startswith(prefix))
                    .order_by(OutboxEvent.seq)
                )
            ).all()
        )


async def removals(auth: AuthHarness, team_id: str) -> list[dict[str, Any]]:  # noqa: F811
    async with (await _db(auth)).session() as db:
        rows = await db.execute(
            text(
                "SELECT details FROM audit_events WHERE team_id = :t"
                " AND action = 'team_repository.member_removed' ORDER BY seq"
            ),
            {"t": uuid.UUID(team_id)},
        )
        return [r[0] for r in rows.all()]


async def join(w: World, people: People, email: str) -> None:  # noqa: F811
    token = await invite(w.auth, await w.as_(LEADER), w.team_id, email)
    assert (await accept(await people(email), token)).status_code == 200


# --- the demo ---------------------------------------------------------------------------------


async def test_demo_join_leave_and_account_change_reach_github_within_5_minutes(
    timeline: Timeline,
    people: People,  # noqa: F811
) -> None:
    w, fake, t = timeline.w, timeline.w.gh, timeline
    fake.add_user("noor-pcdemo-x9")
    fake.add_user("lena-new-pcdemo-x9")
    accept_invitation(fake, "lena-leads")
    accept_invitation(fake, "maya-makes")
    assert await collaborators(w) == {"lena-leads", "maya-makes"}

    # 1. Add a member: Noor joins the approved team and gives her GitHub username.
    await join(w, people, NOOR)
    before = await outbox_types(w, "intake.")  # Lena and Maya verified before creation
    at = await t.change(lambda: save_username(w, NOOR, "noor-pcdemo-x9"))
    assert await outbox_types(w, "intake.") == [*before, "intake.github_verified"]
    took = await t.until(lambda: has_access(w, "noor-pcdemo-x9"), since=at)
    assert "noor-pcdemo-x9" in await invitees(w)
    assert fake.state.invitations[max(fake.state.invitations)].permission == "push"
    noor = w.members(await w.overview())["Noor"]
    assert noor["status"] == "pending"
    timings = {"join": took}

    # 2. Remove one: the leader removes Maya, who had accepted. Her access goes.
    maya_id = w.members(await w.overview())["Maya"]["user_id"]
    at = await t.change(lambda: remove_member(w, maya_id))

    async def maya_gone() -> bool:
        return not await has_access(w, "maya-makes")

    took = await t.until(maya_gone, since=at)
    assert "maya-makes" not in await collaborators(w)
    timings["leave"] = took

    # 3. Change a member's GitHub account: Lena (accepted as lena-leads) now uses
    # lena-new-pcdemo-x9.
    at = await t.change(lambda: save_username(w, LEADER, "lena-new-pcdemo-x9"))
    assert (await outbox_types(w, "intake."))[-1] == "intake.github_verified"

    async def switched() -> bool:
        return not await has_access(w, "lena-leads") and await has_access(w, "lena-new-pcdemo-x9")

    took = await t.until(switched, since=at)
    assert await collaborators(w) == set()
    assert await invitees(w) == {"noor-pcdemo-x9", "lena-new-pcdemo-x9"}
    lena = w.members(await w.overview())["Lena Leader"]
    assert lena["status"] == "pending"
    timings["account change"] = took
    # Worst case is one sync interval plus the paced mutations, well inside 5 minutes.
    assert all(took <= ONE_RUN for took in timings.values()), timings

    # Every change is audited, with why access went.
    actions = await audit_actions(w.auth, w.team_id)
    assert (
        actions.count("team_repository.member_invited") >= 4
    )  # Lena, Maya, Noor, lena-new-pcdemo-x9
    reasons = {(d["github_user_id"], d["reason"]) for d in await removals(w.auth, w.team_id)}
    assert reasons == {
        (fake.state.get_user("maya-makes").id, "left_team"),
        (fake.state.get_user("lena-leads").id, "account_changed"),
    }
    # Every GitHub mutation went through the client's pacer (one per installation).
    kinds = {(m, p.rsplit("/", 2)[-2]) for m, p in t.mutations}
    assert ("PUT", "collaborators") in kinds  # invitations
    assert ("DELETE", "collaborators") in kinds  # removals


async def remove_member(w: World, user_id: str) -> None:
    removed = await send(await w.as_(LEADER), "DELETE", f"/api/teams/{w.team_id}/members/{user_id}")
    assert removed.status_code in (200, 204), removed.text


# --- the rules around it ------------------------------------------------------------------------


async def test_a_member_already_verified_is_invited_by_the_safety_net(
    timeline: Timeline,
    people: People,  # noqa: F811
) -> None:
    """No event at all (a membership that arrives with a verified intake): the next sync run
    compares the team with the invitations and invites them."""
    w, t = timeline.w, timeline
    w.gh.add_user("noor-pcdemo-x9")
    await people(NOOR)  # signs in once, so the account exists

    async def arrive() -> None:
        async with (await _db(w.auth)).session() as db:
            user = await find_user_by_email(db, NOOR)
            assert user is not None
            membership = Membership(
                team_id=uuid.UUID(w.team_id),
                event_id=uuid.UUID(w.event_id),
                user_id=user.id,
                role=MemberRole.MEMBER.value,
                is_builder=False,
            )
            db.add(membership)
            await db.flush()
            db.add(
                Intake(
                    membership_id=membership.id,
                    github_username="noor-pcdemo-x9",
                    github_user_id=w.gh.state.get_user("noor-pcdemo-x9").id,
                    github_verified=True,
                    github_checked_at=datetime.now(UTC),
                )
            )
            await db.commit()

    at = await t.change(arrive)
    took = await t.until(lambda: has_access(w, "noor-pcdemo-x9"), since=at)
    assert took <= ONE_RUN


async def test_the_builder_flag_does_not_change_repo_access(timeline: Timeline) -> None:
    """GIT-03 invites every team member and GIT-06 lets only members in: access follows
    membership, so making someone a builder or not changes nothing on GitHub."""
    w, t = timeline.w, timeline
    leader = await w.as_(LEADER)
    maya_id = w.members(await w.overview())["Maya"]["user_id"]
    url = f"/api/teams/{w.team_id}/members/{maya_id}"
    for is_builder in (True, False):

        async def flag(value: bool = is_builder) -> None:
            await ok(leader, "PATCH", url, {"is_builder": value})

        at = await t.change(flag)
        t.clock.now = at + BOUND
        for job in t.jobs.values():
            await job.run(w.orch)
    assert await has_access(w, "maya-makes")
    assert t.mutations == []
    assert "team_repository.member_removed" not in await audit_actions(w.auth, w.team_id)


async def test_a_rename_of_the_same_account_changes_nothing(timeline: Timeline) -> None:
    w, t, fake = timeline.w, timeline, timeline.w.gh
    invitations = dict(fake.state.invitations)
    fake.rename_user("maya-makes", "maya-builds")  # same id, new login
    before = await outbox_types(w, "intake.")
    at = await t.change(lambda: save_username(w, MAYA, "maya-builds"))
    assert await outbox_types(w, "intake.") == before  # the same account: no event
    t.clock.now = at + BOUND
    await t.jobs["team_repos.sync_members"].run(w.orch)
    assert t.mutations == []
    assert fake.state.invitations == invitations  # her invitation stands


async def test_a_cleared_username_loses_access(timeline: Timeline) -> None:
    """``intake.github_unverified``: the verified account is gone from the intake, so its
    access goes; nothing new is invited."""
    w, t = timeline.w, timeline
    at = await t.change(lambda: save_username(w, MAYA, ""))
    assert (await outbox_types(w, "intake."))[-1] == "intake.github_unverified"

    async def gone() -> bool:
        return not await has_access(w, "maya-makes")

    assert await t.until(gone, since=at) <= ONE_RUN
    assert w.members(await w.overview())["Maya"]["status"] == "no_username"
    [removal] = await removals(w.auth, w.team_id)
    assert removal["reason"] == "account_changed"


async def test_switching_back_before_the_sync_leaves_the_account_alone(
    timeline: Timeline,
) -> None:
    """Maya saves another account and then her own again before the job runs: the late
    events don't mark her account for removal, and GitHub is not asked to change anything."""
    w, t = timeline.w, timeline
    w.gh.add_user("maya-other-pcdemo-x9")

    async def held(_database: object) -> None:
        """A slow dispatcher: nothing runs until both saves are in."""

    async def flip_flop() -> None:
        outbox.set_dispatch_trigger(held)
        try:
            await save_username(w, MAYA, "maya-other-pcdemo-x9")
            await save_username(w, MAYA, "maya-makes")
        finally:
            outbox.set_dispatch_trigger(None)

    at = await t.change(flip_flop)
    async with (await _db(w.auth)).session() as db:
        statuses = set((await db.scalars(select(TeamRepoCollaborator.status))).all())
    assert "removing" not in statuses
    # Lena and Maya before creation, then maya-other-pcdemo-x9 and maya-makes again.
    assert await outbox_types(w, "intake.") == ["intake.github_verified"] * 4
    t.clock.now = at + BOUND
    await t.jobs["team_repos.sync_members"].run(w.orch)
    assert await has_access(w, "maya-makes")
    assert not await has_access(w, "maya-other-pcdemo-x9")
    assert [m for m in t.mutations if "maya-makes" in m[1]] == []


async def test_with_an_orchestrator_here_the_sync_runs_right_after_the_event(
    timeline: Timeline,
    people: People,  # noqa: F811
) -> None:
    """Where the dispatcher and an orchestrator share a process (the worker once it dispatches
    the outbox; the API locally), the subscriber queues the sync job after its commit instead
    of leaving it to the next tick."""
    w = timeline.w
    w.gh.add_user("noor-pcdemo-x9")
    await join(w, people, NOOR)
    runner = w.orch.runner
    assert isinstance(runner, RecordingRunner)
    service.set_local_orchestrator(w.orch)
    await save_username(w, NOOR, "noor-pcdemo-x9")
    await outbox.drain(await _db(w.auth))
    for _ in range(50):  # the queueing task runs on the loop after the commit
        if any(name == SYNC_JOB for name, _, _ in runner.deferred):
            break
        await asyncio.sleep(0.01)
    assert SYNC_JOB in [name for name, _, _ in runner.deferred]
    assert SYNC_JOB in {job.name for job in w.repo_part.periodic}
    await runner.handlers[SYNC_JOB]({})
    assert await has_access(w, "noor-pcdemo-x9")


async def test_saving_the_verified_name_while_github_is_down_keeps_access(
    timeline: Timeline,
) -> None:
    """A degraded check (GitHub down, or rate-limiting us) for the login already verified,
    in any case: the verified account stays, nothing is emitted, access stays."""
    w, t = timeline.w, timeline
    for kind, count in (("primary", 1), ("server_error", 2)):  # the client retries a 5xx once
        before = await outbox_types(w, "intake.")
        w.gh.fail_next(kind, path_prefix="/users/", method="GET", count=count)  # type: ignore[arg-type]
        at = await t.change(lambda: save_username(w, MAYA, "Maya-Makes"))
        saved = await ok(await w.as_(MAYA), "GET", f"/api/intake/teams/{w.team_id}/me")
        assert saved["answers"]["github"]["verified"] is True
        assert await outbox_types(w, "intake.") == before
        t.clock.now = at + BOUND
        await t.jobs["team_repos.sync_members"].run(w.orch)
        assert await has_access(w, "maya-makes")
    assert t.mutations == []


async def test_intake_events_carry_ids_only(timeline: Timeline) -> None:
    w, fake = timeline.w, timeline.w.gh
    fake.add_user("lena-new-pcdemo-x9")
    lena_old = fake.state.get_user("lena-leads").id
    lena_new = fake.state.get_user("lena-new-pcdemo-x9").id
    await save_username(w, LEADER, "lena-new-pcdemo-x9")
    await save_username(w, LEADER, "")
    async with (await _db(w.auth)).session() as db:
        events = (
            await db.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.team_id == uuid.UUID(w.team_id))
                .where(OutboxEvent.type.startswith("intake."))
                .order_by(OutboxEvent.seq)
            )
        ).all()
        lena = await find_user_by_email(db, LEADER)
        assert lena is not None
        membership = await db.scalar(
            select(Membership.id).where(
                Membership.team_id == uuid.UUID(w.team_id), Membership.user_id == lena.id
            )
        )
    verified, unverified = events[-2], events[-1]
    common = {
        "team_id": w.team_id,
        "event_id": w.event_id,
        "user_id": str(lena.id),
        "membership_id": str(membership),
    }
    assert verified.type == "intake.github_verified"
    assert verified.payload == {
        **common,
        "github_user_id": lena_new,
        "previous_github_user_id": lena_old,
    }
    assert unverified.type == "intake.github_unverified"
    assert unverified.payload == {**common, "previous_github_user_id": lena_new}
    for event in events:  # ids and nothing else: no logins, avatars or addresses
        assert set(event.payload) <= {*common, "github_user_id", "previous_github_user_id"}
        assert "lena" not in str(event.payload).lower()


@pytest.mark.parametrize(
    ("max_attempts", "state"), [(5, "creating_repo"), (1, "failed")], ids=["retrying", "failed"]
)
async def test_a_leaver_loses_access_while_the_creation_is_stuck(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    max_attempts: int,
    state: str,
) -> None:
    """The creation invited Lena and Maya, then GitHub failed on Daniel's invitation: the
    environment stays in ``creating_repo`` (retrying) or ends ``failed``. (Wiring comes before
    the invitations, so a wiring failure leaves nobody to remove.) Maya is removed from the
    team: her access still goes within 5 minutes, and nobody new is invited meanwhile."""
    with fake_github(tmp_path) as fake:
        async for w in make_world(
            auth,
            people,
            fake,
            monkeypatch,
            verified=(LEADER, MAYA, DANIEL),
            max_attempts=max_attempts,
        ):
            name = (await w.overview())["suggested_name"]
            fake.fail_next(
                "server_error",
                path_prefix=f"/repos/{fake.org}/{name}/collaborators/daniel-pcdemo-x9",
                method="PUT",
                count=2,
            )
            await w.create()
            await w.run_job()
            assert (await w.env()).state == state
            await leaver_loses_access_while_stuck(w, monkeypatch)


async def leaver_loses_access_while_stuck(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await invitees(w) == {"lena-leads", "maya-makes"}
    t = start_timeline(w, monkeypatch)
    maya_id = w.members(await w.overview())["Maya"]["user_id"]

    async def maya_gone() -> bool:
        return not await has_access(w, "maya-makes")

    at = await t.change(lambda: remove_member(w, maya_id))
    assert await t.until(maya_gone, since=at) <= ONE_RUN
    assert await invitees(w) == {"lena-leads"}  # Daniel waits for the creation
    [removal] = await removals(w.auth, w.team_id)
    assert removal["reason"] == "left_team"
