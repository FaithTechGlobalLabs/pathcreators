"""The close policy engine's rules (E13.S2: D-10, CLS-02, CLS-03, M-9) on a real platform
database as the app role, with scripted parts, the in-memory GitHub and a scripted database
copy: every environment closes, timers come from ``ClosePolicySettings``, steps retry and fail
visibly, a manager retries them, transfers can be refused or not accepted, the policy can be
off, a reopened event pauses, a removal under way finishes, and a closed event is never
provisioned again. The end-to-end demo is ``test_team_close_demo.py``."""

from __future__ import annotations

import asyncio
import base64
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.db.session import Database
from pathcreators.domain import audit
from pathcreators.domain.events.models import Event
from pathcreators.integrations.github import GitHubUnavailableError, InMemoryGitHubClient, RepoRef
from pathcreators.orchestrator.framework import close_requests, service
from pathcreators.orchestrator.framework.engine import Orchestrator
from pathcreators.orchestrator.framework.reconciler import ReconcileError
from pathcreators.orchestrator.framework.service import EnvironmentRequestError
from pathcreators.orchestrator.framework.settings import OrchestratorSettings
from pathcreators.orchestrator.reconcilers.close_policy import (
    AppRemove,
    DatabaseDrop,
    DatabaseDump,
    RepoArchive,
    RepoOfferEnd,
    RepoTransfer,
    _GitHub,
)
from pathcreators.orchestrator.state.models import TeamClose, TeamCloseStep
from pathcreators.security.credentials.crypto import MasterKey
from pathcreators.team_close.crypto import DumpKeys
from pathcreators.team_close.pgdump import DumpError
from pathcreators.team_close.service import outcomes, report_csv
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import LocalDumpStore
from tests.db._orchestrator_support import Clock, RecordingRunner, Scripted, seed_team
from tests.db.test_orchestrator import actions, database, env_of  # noqa: F401 - fixture

SETTINGS = OrchestratorSettings(
    orchestrator_max_attempts=3,
    orchestrator_backoff_base_seconds=10,
    orchestrator_backoff_max_seconds=60,
    orchestrator_step_timeout_seconds=5,
)
POLICY = ClosePolicySettings(
    close_policy_repo_transfer_days=7,
    close_policy_app_keep_days=2,
    close_policy_database_keep_days=5,
)
ORG = "faithtech-local"
NOTICE = timedelta(hours=24)
LEADER_LOGIN = "lena-leads"


@dataclass
class FakeDump:
    """``pg_dump`` stand-in for the real ``database_dump`` step: fails ``fail`` times (-1:
    always), then writes a copy. ``verify`` stands in for ``pg_restore --list``."""

    fail: int = 0
    runs: int = 0
    fail_from: int | None = None
    """Every run from this one on fails (the database became unreachable later)."""
    grow_from: int | None = None
    """From this run on, the copy is 2 MB (over a 1 MB cap)."""

    async def __call__(self, *, name: str, target: Path) -> None:
        self.runs += 1
        late = self.fail_from is not None and self.runs >= self.fail_from
        if self.fail == -1 or self.runs <= self.fail or late:
            raise ReconcileError("pg_dump failed (exit code 1): the server couldn't be reached.")
        data = b"PGDMP fake copy of " + name.encode() + b" run " + bytes([self.runs])
        if self.grow_from is not None and self.runs >= self.grow_from:
            data += b"\0" * (2 * 1024 * 1024)
        await asyncio.to_thread(target.write_bytes, data)

    @staticmethod
    async def verify(path: Path) -> None:
        if not (await asyncio.to_thread(path.read_bytes)).startswith(b"PGDMP"):
            raise DumpError("pg_restore failed (exit code 1): the copy isn't a valid archive.")


class RecordingStore(LocalDumpStore):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.deleted: list[str] = []

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        await super().delete(key)


def make_keys() -> DumpKeys:
    return DumpKeys(MasterKey.from_b64(base64.b64encode(os.urandom(32)).decode(), secret_name="t"))


@dataclass
class World:
    orch: Orchestrator
    clock: Clock
    github: InMemoryGitHubClient
    parts: dict[str, Scripted]
    dump: FakeDump
    store: RecordingStore
    database: Database

    async def close_event(self, event_id: uuid.UUID) -> datetime:
        """E13.S1's cut-off for the event's current window, an hour after it closed. Returns
        when the event ended (the periods count from there)."""
        async with self.database.session() as s:
            event = await s.get(Event, event_id)
            assert event is not None
            await s.execute(
                text(
                    "INSERT INTO access_closures (event_id, window_closes_at, closed_at,"
                    " tokens_revoked, early) VALUES (:e, :w, :w, 0, false)"
                ),
                {"e": event_id, "w": event.window_closes_at},
            )
            await s.commit()
            ended = max(event.ends_at, event.window_closes_at)
            self.clock.now = event.window_closes_at + timedelta(hours=1)
        return ended

    async def run(self, *teams: uuid.UUID) -> None:
        for team in teams:
            await self.orch.reconcile_team(team)

    async def steps(self, team_id: uuid.UUID) -> dict[str, TeamCloseStep]:
        async with self.database.session() as s:
            close = (await s.scalars(select(TeamClose).where(TeamClose.team_id == team_id))).one()
            rows = (
                await s.scalars(select(TeamCloseStep).where(TeamCloseStep.close_id == close.id))
            ).all()
            return {r.step: r for r in rows}

    async def close_row(self, team_id: uuid.UUID) -> TeamClose:
        async with self.database.session() as s:
            return (await s.scalars(select(TeamClose).where(TeamClose.team_id == team_id))).one()

    async def add_repo(self, event_id: uuid.UUID, team_id: uuid.UUID, name: str) -> int:
        repo = await self.github.create_repo_from_template(name, template="pathcreators-template")
        async with self.database.session() as s:
            await s.execute(
                text(
                    "INSERT INTO team_repositories (team_id, event_id, name, github_id, full_name,"
                    " html_url, requested_at) VALUES (:t, :e, :n, :g, :f, :h, now())"
                ),
                {
                    "t": team_id,
                    "e": event_id,
                    "n": name,
                    "g": repo.id,
                    "f": repo.full_name,
                    "h": repo.html_url,
                },
            )
            await s.commit()
        return repo.id


def make_world(
    database: Database,  # noqa: F811
    root: Path,
    *,
    policy: ClosePolicySettings = POLICY,
    dump: FakeDump | None = None,
) -> World:
    github = InMemoryGitHubClient([LEADER_LOGIN], org=ORG)
    gh = _GitHub(github, ORG)
    parts = {
        "namespace": Scripted("namespace"),
        "database": Scripted("database", ("namespace",)),
        "web_address": Scripted("web_address", ("namespace",)),
    }
    dump = dump or FakeDump()
    store = RecordingStore(root / "dumps")
    keys = make_keys()
    clock = Clock()
    settings = TeamCloseSettings(team_close_transfer_accept_hours=24, team_close_dump_max_mb=1)
    orch = Orchestrator(
        database,
        RecordingRunner(),
        list(parts.values()),
        SETTINGS,
        clock=clock,
        close_policy=policy,
        close_steps=[
            RepoArchive(gh),
            RepoTransfer(gh, settings),
            RepoOfferEnd(gh),
            DatabaseDump(store, settings, keys=keys, dumper=dump, verifier=dump.verify),
            AppRemove(),
            DatabaseDrop(store, keys=keys, verifier=dump.verify, settings=settings),
        ],
    )
    orch.install()
    return World(orch, clock, github, parts, dump, store, database)


async def provisioned_team(
    w: World, *, event_id: uuid.UUID | None = None, name: str = "Lumen"
) -> tuple[uuid.UUID, uuid.UUID]:
    async with w.database.session() as s:
        event_id, team_id = await seed_team(s, event_id=event_id, name=name)
        await w.orch.ensure_environment(s, team_id)
        await s.commit()
    await w.run(team_id)
    return event_id, team_id


def states(rows: dict[str, TeamCloseStep]) -> dict[str, str]:
    return {k: v.state for k, v in rows.items()}


# --- closing --------------------------------------------------------------------------------


async def test_every_environment_closes_and_the_steps_follow_the_policy(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    w.parts["database"].fail_teams = {"Broken": -1}
    event_id, lumen = await provisioned_team(w)
    _, broken = await provisioned_team(w, event_id=event_id, name="Broken")
    repo_id = await w.add_repo(event_id, lumen, "bn1-lumen")
    assert (await env_of(database, lumen))[0].state == "awaiting_repo"
    assert (await env_of(database, broken))[0].state == "provisioning"  # retrying its database

    closes = await w.close_event(event_id)
    assert set(await w.orch.sweep()) >= {lumen, broken}
    await w.run(lumen, broken)

    env, _ = await env_of(database, lumen)
    assert env.state == "closed"
    assert (await env_of(database, broken))[0].state == "closed"
    rows = await w.steps(lumen)
    assert {k: v.due_at for k, v in rows.items()} == {
        "repo_archive": closes,
        "repo_offer_end": closes + timedelta(days=7),
        "database_dump": closes,
        "app_remove": closes + timedelta(days=2),
        "database_drop": closes + timedelta(days=5),
    }
    assert states(rows) == {
        "repo_archive": "succeeded",
        "repo_offer_end": "pending",
        "database_dump": "succeeded",
        "app_remove": "pending",
        "database_drop": "pending",
    }
    found = await w.github.get_repo_by_id(repo_id)
    assert found is not None
    assert found.archived
    broken_rows = await w.steps(broken)
    assert broken_rows["repo_archive"].state == "skipped"
    assert broken_rows["repo_archive"].details["reason"] == "no_repository"
    assert broken_rows["database_dump"].state == "retrying"  # a database still being set up
    assert "team_environment.closed" in await actions(database, lumen)
    assert "team_close.started" in await actions(database, lumen)

    # Running again changes nothing (idempotent): no new steps, nothing re-run.
    runs = w.dump.runs
    await w.run(lumen)
    assert w.dump.runs == runs
    assert states(await w.steps(lumen)) == states(rows)


async def test_the_timers_remove_the_app_then_the_database(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    first_copy = (await w.close_row(team)).dump_key

    w.clock.advance(timedelta(days=2).total_seconds())
    assert team in await w.orch.sweep()
    await w.run(team)
    _, parts = await env_of(database, team)
    assert set(parts) == {"database"}  # route and namespace are gone; the database stays
    assert [t for t, _ in w.parts["namespace"].torn_down] == ["Lumen"]
    assert [t for t, _ in w.parts["web_address"].torn_down] == ["Lumen"]
    rows = await w.steps(team)
    assert rows["app_remove"].state == "succeeded"
    # A fresh copy once the app can't write any more; the old one is replaced.
    assert rows["database_dump"].state == "succeeded"
    latest = (await w.close_row(team)).dump_key
    assert latest != first_copy

    w.clock.advance(timedelta(days=3).total_seconds())
    await w.run(team)
    _, parts = await env_of(database, team)
    assert parts == {}
    assert [t for t, _ in w.parts["database"].torn_down] == ["Lumen"]
    assert (await w.close_row(team)).dump_key is None
    assert w.store.deleted == [first_copy, latest]  # replaced, then gone with the database
    env, _ = await env_of(database, team)
    assert env.state == "closed"  # the transfer offer is still open

    w.clock.advance(timedelta(days=2).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_offer_end"].state == "succeeded"
    assert rows["repo_offer_end"].details["kept"] == "archived_in_org"
    env, _ = await env_of(database, team)
    assert env.state == "archived"  # §6.2: Closed --> Archived, close policy applied
    assert (await w.close_row(team)).finished_at is not None
    found = outcomes(await w.close_row(team), rows)
    assert (found.repository, found.app, found.database, found.errors) == (
        "kept",
        "removed",
        "deleted",
        [],
    )


async def test_a_failing_step_retries_then_waits_for_a_person(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path, dump=FakeDump(fail=-1))
    event_id, team = await provisioned_team(w)
    await w.close_event(event_id)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_dump"].state == "retrying"
    assert rows["database_dump"].next_attempt_at is not None
    for _ in range(3):
        w.clock.advance(120)
        await w.run(team)
    rows = await w.steps(team)
    assert rows["database_dump"].state == "failed"
    assert rows["database_dump"].attempts == 3
    assert "pg_dump" in (rows["database_dump"].last_error or "")
    assert "team_close.step_failed" in await actions(database, team)
    env, _ = await env_of(database, team)
    assert env.last_error is not None
    assert env.last_error.startswith("Copy the database")

    # The database is never dropped without a copy.
    w.clock.advance(timedelta(days=5).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_drop"].state == "failed"
    assert "latest copy of the database failed" in (rows["database_drop"].last_error or "")
    _, parts = await env_of(database, team)
    assert "database" in parts

    close = await w.close_row(team)
    found = outcomes(close, rows)
    assert found.database == "failed"
    assert len(found.errors) == 2

    # A manager fixes it and retries both steps.
    w.dump.fail = 0
    async with database.session() as s:
        manager = audit.Actor.user(uuid.UUID(int=1))
        await s.execute(
            text("INSERT INTO users (id, email, display_name) VALUES (:i, 'm@example.org', 'M')"),
            {"i": manager.user_id},
        )
        await s.commit()
        await close_requests.retry_step(s, team, "database_dump", actor=manager)
        with pytest.raises(EnvironmentRequestError, match="hasn't failed"):
            await close_requests.retry_step(s, team, "repo_archive", actor=manager)
    await w.run(team)
    async with database.session() as s:
        await close_requests.retry_step(s, team, "database_drop", actor=manager)
    await w.run(team)
    rows = await w.steps(team)
    assert states(rows)["database_dump"] == "succeeded"
    assert states(rows)["database_drop"] == "succeeded"
    assert "team_close.step_retry_requested" in await actions(database, team)


# --- the repository transfer ------------------------------------------------------------------


async def request_transfer(w: World, team: uuid.UUID, repo_id: int) -> None:
    async with w.database.session() as s:
        leader = await s.scalar(text("SELECT leader_user_id FROM teams WHERE id = :t"), {"t": team})
        await close_requests.request_transfer(
            s,
            team,
            actor=audit.Actor.user(leader),
            github_user_id=(await w.github.get_user(LEADER_LOGIN)).id,  # type: ignore[union-attr]
            github_login=LEADER_LOGIN,
            repo=(repo_id, f"{ORG}/bn1-lumen", f"https://github.local/{ORG}/bn1-lumen"),
            notice=NOTICE,
            now=w.clock.now,
        )


def after_notice(w: World) -> None:
    w.clock.advance(NOTICE.total_seconds() + 1)


async def test_transfer_to_the_leader(database: Database, tmp_path: Path) -> None:  # noqa: F811
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    await request_transfer(w, team, repo_id)
    with pytest.raises(EnvironmentRequestError, match="under way"):
        await request_transfer(w, team, repo_id)
    await w.run(team)  # the notice period: every member was told, nothing moves yet
    still = await w.github.get_repo_by_id(repo_id)
    assert still is not None
    assert still.archived
    assert still.owner == ORG
    after_notice(w)
    await w.run(team)
    assert w.github.transferred[repo_id].ref.owner == LEADER_LOGIN
    assert w.github.transferred[repo_id].ref.archived is False  # theirs, writable
    close = await w.close_row(team)
    assert close.transferred_at is not None
    assert close.transferred_url == f"https://github.local/{LEADER_LOGIN}/bn1-lumen"
    with pytest.raises(EnvironmentRequestError, match="moved already"):
        await request_transfer(w, team, repo_id)
    # The offer's end has nothing left to do.
    w.clock.advance(timedelta(days=7).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_offer_end"].state == "skipped"
    assert outcomes(await w.close_row(team), rows).repository == "transferred"


async def test_transfer_not_accepted_in_time_is_archived_again(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    w.github.transfers_need_acceptance = True
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    await request_transfer(w, team, repo_id)
    after_notice(w)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_transfer"].state == "waiting"
    assert outcomes(await w.close_row(team), rows).repository == "transfer_requested"

    w.clock.advance(timedelta(hours=25).total_seconds())  # GitHub's request expired (1 day)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_transfer"].state == "skipped"
    assert rows["repo_transfer"].details["reason"] == "not_accepted"
    found = await w.github.get_repo_by_id(repo_id)
    assert found is not None
    assert found.archived
    assert found.owner == ORG
    # The leader may ask again while the offer lasts; this time they accept.
    w.github.pending_transfers.clear()
    await request_transfer(w, team, repo_id)
    after_notice(w)
    await w.run(team)
    w.github.accept_transfer(repo_id)
    w.clock.advance(120)
    await w.run(team)
    assert (await w.steps(team))["repo_transfer"].state == "succeeded"


async def test_transfer_after_the_offer_is_refused(database: Database, tmp_path: Path) -> None:  # noqa: F811
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    w.clock.advance(timedelta(days=8).total_seconds())
    await w.run(team)
    with pytest.raises(EnvironmentRequestError, match="offer to move the repository has ended"):
        await request_transfer(w, team, repo_id)


async def test_transfer_to_an_account_that_is_gone(database: Database, tmp_path: Path) -> None:  # noqa: F811
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    await request_transfer(w, team, repo_id)
    w.github.delete_user(LEADER_LOGIN)
    after_notice(w)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_transfer"].state == "failed"  # not retryable: a person must act
    assert "doesn't exist any more" in (rows["repo_transfer"].last_error or "")
    found = await w.github.get_repo_by_id(repo_id)
    assert found is not None
    assert found.archived


async def test_any_member_can_cancel_during_the_notice(database: Database, tmp_path: Path) -> None:  # noqa: F811
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    await request_transfer(w, team, repo_id)
    member = audit.Actor.user(uuid.UUID(int=7))
    async with database.session() as s:
        await s.execute(
            text("INSERT INTO users (id, email, display_name) VALUES (:i, 'x@example.org', 'X')"),
            {"i": member.user_id},
        )
        await s.commit()
        await close_requests.cancel_transfer(s, team, actor=member, now=w.clock.now)
    after_notice(w)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_transfer"].state == "skipped"
    assert rows["repo_transfer"].details["reason"] == "cancelled"
    assert repo_id not in w.github.transferred  # nothing moved
    assert "team_close.transfer_cancelled" in await actions(database, team)
    # Asked again, and the notice has passed: too late to cancel.
    await request_transfer(w, team, repo_id)
    after_notice(w)
    async with database.session() as s:
        with pytest.raises(EnvironmentRequestError, match="started already"):
            await close_requests.cancel_transfer(s, team, actor=member, now=w.clock.now)


async def test_a_failed_transfer_leaves_the_repository_read_only(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    await request_transfer(w, team, repo_id)

    async def down(repo: str, new_owner: str) -> RepoRef:
        raise GitHubUnavailableError("GitHub answered 502 to a POST")

    w.github.transfer_repo = down  # type: ignore[method-assign]  # GitHub is down
    after_notice(w)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_transfer"].state == "retrying"
    found = await w.github.get_repo_by_id(repo_id)
    assert found is not None
    assert found.archived  # archived again before the step gave up this attempt


async def test_a_repository_that_vanished_is_missing_not_transferred(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    await w.add_repo(event_id, team, "bn1-lumen")
    w.github.repos.pop("bn1-lumen")  # an org owner deleted or moved it by hand
    await w.close_event(event_id)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_archive"].state == "failed"
    assert rows["repo_archive"].details["reason"] == "repo_missing"
    found = outcomes(await w.close_row(team), rows)
    assert found.repository == "missing"
    assert found.errors
    assert "PathCreators didn't move it" in found.errors[0]


async def test_no_database_is_dropped_without_a_verified_copy(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Regression (review blocker): the database is being re-provisioned at the cut-off, so it
    can't be copied. The copy step must not skip it, and the drop must never run."""
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    async with database.session() as s:
        actor = audit.Actor.user(uuid.UUID(int=3))
        await s.execute(
            text("INSERT INTO users (id, email, display_name) VALUES (:i, 'r@example.org', 'R')"),
            {"i": actor.user_id},
        )
        await s.commit()
        await service.reprovision(s, team, "database", actor=actor)
    _, parts = await env_of(database, team)
    assert parts["database"].state == "pending"  # re-provision asked, not run yet
    await w.close_event(event_id)
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_dump"].state == "retrying"  # never skipped
    for _ in range(3):
        w.clock.advance(120)
        await w.run(team)
    assert (await w.steps(team))["database_dump"].state == "failed"  # visible
    w.clock.advance(timedelta(days=5).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_drop"].state == "failed"
    assert rows["database_drop"].details["reason"] == "latest_copy_failed"
    assert w.parts["database"].torn_down == []  # the database was never dropped
    _, parts = await env_of(database, team)
    assert "database" in parts
    assert w.dump.runs == 0  # nothing was copied from a database being repaired


async def test_a_copy_that_does_not_read_back_keeps_the_database(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    await w.close_event(event_id)
    await w.run(team)
    w.clock.advance(timedelta(days=2).total_seconds())
    await w.run(team)  # the app goes, and the last copy is taken
    close = await w.close_row(team)
    assert close.dump_key is not None
    assert close.dump_verified_at is not None
    stored = w.store.root / close.dump_key
    raw = stored.read_bytes()
    assert b"PGDMP" not in raw  # encrypted at rest
    stored.write_bytes(raw[:-5])  # damaged on disk
    w.clock.advance(timedelta(days=3).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_drop"].state == "failed"
    assert rows["database_drop"].details["reason"] == "copy_unverified"
    assert w.parts["database"].torn_down == []


@pytest.mark.parametrize(
    ("dump", "reason"),
    [
        (FakeDump(grow_from=2), "too_large"),  # grew past the cap after the close
        (FakeDump(fail_from=2), None),  # the last copy's retries ran out
    ],
)
async def test_a_stale_copy_never_authorises_the_drop(
    database: Database,  # noqa: F811
    tmp_path: Path,
    dump: FakeDump,
    reason: str | None,
) -> None:
    """Regression (review blocker): the copy taken at the close is good, but the one after the
    app is removed fails. The drop must not go ahead on the strength of the old copy."""
    w = make_world(database, tmp_path, dump=dump)
    event_id, team = await provisioned_team(w)
    await w.close_event(event_id)
    await w.run(team)
    first = await w.close_row(team)
    assert first.dump_key is not None
    assert first.dump_verified_at is not None  # a good copy from the close
    w.clock.advance(timedelta(days=2).total_seconds())
    for _ in range(4):  # the app goes; the last copy fails (and its retries run out)
        await w.run(team)
        w.clock.advance(120)
    rows = await w.steps(team)
    assert rows["app_remove"].state == "succeeded"
    assert rows["database_dump"].state == "failed"
    if reason:
        assert rows["database_dump"].details["reason"] == reason
    w.clock.advance(timedelta(days=3).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_drop"].state == "failed"
    assert rows["database_drop"].details["reason"] == "latest_copy_failed"
    assert w.parts["database"].torn_down == []  # kept
    assert (await w.close_row(team)).dump_key == first.dump_key  # the old copy stays too


async def test_no_drop_while_the_app_is_not_removed(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    w.parts["namespace"].fail_teardown = {"Lumen": -1}
    event_id, team = await provisioned_team(w)
    await w.close_event(event_id)
    await w.run(team)
    w.clock.advance(timedelta(days=2).total_seconds())
    for _ in range(4):
        await w.run(team)
        w.clock.advance(120)
    assert (await w.steps(team))["app_remove"].state == "failed"
    w.clock.advance(timedelta(days=3).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["database_drop"].state == "failed"
    assert rows["database_drop"].details["reason"] == "app_not_removed"
    assert w.parts["database"].torn_down == []


async def test_a_transfer_that_gives_up_is_read_only_and_the_offer_end_finds_the_move(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    w.github.transfers_need_acceptance = True
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    await request_transfer(w, team, repo_id)
    after_notice(w)
    await w.run(team)  # GitHub accepted the request; waiting for the leader
    assert (await w.steps(team))["repo_transfer"].state == "waiting"
    writable = await w.github.get_repo_by_id(repo_id)
    assert writable is not None
    assert not writable.archived  # un-archived for the move

    async def unreachable(user_id: int) -> object:
        raise GitHubUnavailableError("couldn't reach GitHub (ConnectError)")

    w.github.get_user_by_id = unreachable  # type: ignore[method-assign,assignment]
    for _ in range(4):
        w.clock.advance(timedelta(minutes=5).total_seconds())
        await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_transfer"].state == "failed"
    after = await w.github.get_repo_by_id(repo_id)
    assert after is not None
    assert after.archived  # read-only again when the step gave up

    # The leader accepts on GitHub later anyway: the repository leaves the org. At the
    # offer's end it is found at the leader's account and reported as transferred.
    w.github.accept_transfer(repo_id)
    w.clock.advance(timedelta(days=7).total_seconds())
    await w.run(team)
    rows = await w.steps(team)
    assert rows["repo_offer_end"].state == "skipped"
    assert rows["repo_offer_end"].details == {"reason": "transferred", "confirmed": True}
    close = await w.close_row(team)
    assert close.transferred_at is not None
    assert close.transferred_url == f"https://github.local/{LEADER_LOGIN}/bn1-lumen"
    assert outcomes(close, rows).repository == "transferred"


# --- interactions ------------------------------------------------------------------------------


async def test_a_closed_event_is_never_provisioned_again(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    await w.close_event(event_id)
    await w.run(team)
    async with database.session() as s:
        _, late = await seed_team(s, event_id=event_id, name="Late")
        assert await w.orch.ensure_environment(s, late) is None  # team.approved after close
        await s.commit()
    assert late not in await w.orch.sweep()
    async with database.session() as s:
        count = await s.scalar(
            text("SELECT count(*) FROM team_environments WHERE team_id = :t"), {"t": late}
        )
        assert count == 0
        actor = audit.Actor.user(uuid.UUID(int=2))
        with pytest.raises(EnvironmentRequestError) as refused:
            await service.request_provisioning(s, late, actor=actor)
        assert refused.value.code == "event_closed"
        for call in (
            service.reprovision(s, team, "database", actor=actor),
            service.retry(s, team, actor=actor),
            service.request_part(s, team, "repository", actor=actor),
        ):
            with pytest.raises(EnvironmentRequestError) as refused:
                await call
            assert refused.value.code in ("event_closed", "unknown_part")


async def test_with_the_policy_off_environments_close_but_nothing_is_done(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    off = ClosePolicySettings(close_policy_enabled=False)
    w = make_world(database, tmp_path, policy=off)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    await w.close_event(event_id)
    await w.run(team)
    assert (await env_of(database, team))[0].state == "closed"
    assert await w.steps(team) == {}
    found = await w.github.get_repo_by_id(repo_id)
    assert found is not None
    assert not found.archived
    # Turned on later: the next sweep plans and runs the steps.
    on = make_world(database, tmp_path)
    on.github, on.clock = w.github, w.clock
    on.orch.clock = w.clock
    for step in on.orch.closer.steps.values():
        if hasattr(step, "github"):
            step.github = _GitHub(w.github, ORG)
    assert team in await on.orch.sweep()
    await on.orch.reconcile_team(team)
    assert (await on.steps(team))["repo_archive"].state == "succeeded"


async def test_a_reopened_event_pauses_and_the_next_close_moves_the_timers(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    first = await w.close_event(event_id)
    await w.run(team)
    archived = await w.github.get_repo_by_id(repo_id)
    assert archived is not None
    assert archived.archived
    # The manager extends AI access by a day after the cut-off.
    async with database.session() as s:
        await s.execute(
            text(
                "UPDATE events SET window_closes_at = window_closes_at + interval '1 day',"
                " ends_at = ends_at + interval '1 day' WHERE id = :e"
            ),
            {"e": event_id},
        )
        await s.commit()
    assert team in await w.orch.sweep()  # the repository is given back
    await w.run(team)
    reopened = await w.github.get_repo_by_id(repo_id)
    assert reopened is not None
    assert not reopened.archived  # the team can push during the extension
    assert "team_close.reopened" in await actions(database, team)
    w.clock.advance(timedelta(days=2, hours=1).total_seconds())  # past the old app removal
    await w.run(team)
    assert (await w.steps(team))["app_remove"].state == "pending"  # paused while reopened
    second = await w.close_event(event_id)
    await w.run(team)
    again = await w.github.get_repo_by_id(repo_id)
    assert again is not None
    assert again.archived  # read-only again at the next close
    rows = await w.steps(team)
    assert rows["app_remove"].due_at == second + timedelta(days=2)
    assert second == first + timedelta(days=1)
    assert (await w.close_row(team)).closes_at == second
    assert "team_close.reclosed" in await actions(database, team)


async def test_a_removal_under_way_finishes_and_the_repository_is_archived(
    database: Database,  # noqa: F811
    tmp_path: Path,
) -> None:
    w = make_world(database, tmp_path)
    w.parts["database"].fail_teardown = {"Lumen": 1}  # the removal is still going at the close
    event_id, team = await provisioned_team(w)
    repo_id = await w.add_repo(event_id, team, "bn1-lumen")
    async with database.session() as s:
        await s.execute(
            text("UPDATE teams SET status = 'withdrawn', withdrawn_at = now() WHERE id = :t"),
            {"t": team},
        )
        await s.commit()
    await w.run(team)
    assert (await env_of(database, team))[0].state == "removing"
    await w.close_event(event_id)
    async with database.session() as s:  # approved again after the close: changes nothing
        await s.execute(
            text("UPDATE teams SET status = 'approved', withdrawn_at = NULL WHERE id = :t"),
            {"t": team},
        )
        await s.commit()
    w.clock.advance(600)
    await w.run(team)
    async with database.session() as s:
        left = await s.scalar(
            text("SELECT count(*) FROM team_environments WHERE team_id = :t"), {"t": team}
        )
    assert left == 0  # removed, not provisioned again
    assert team in await w.orch.sweep()  # its repository still needs the close policy
    await w.run(team)
    rows = await w.steps(team)
    assert states(rows) == {"repo_archive": "succeeded"}
    found = await w.github.get_repo_by_id(repo_id)
    assert found is not None
    assert found.archived
    close = await w.close_row(team)
    assert close.environment_id is None
    assert close.finished_at is not None


def test_the_csv_never_starts_a_cell_with_a_formula() -> None:
    from pathcreators.team_close.schemas import (
        CloseReportOut,
        CloseReportRow,
        CloseReportSummary,
    )

    row = CloseReportRow(
        team_id=uuid.uuid4(),
        team_name="=HYPERLINK(1)",
        environment_state=None,
        repository="transferred",
        transferred_to="lena-leads",
        transfer_notice_until=None,
        app="removed",
        database="deleted",
        finished=True,
        errors=[],
        steps=[],
    )
    out = CloseReportOut(
        event_id=uuid.uuid4(),
        event_name="x",
        closed=True,
        closes_at=datetime.now(UTC),
        policy_enabled=True,
        clean=True,
        summary=CloseReportSummary(
            teams=1,
            finished=1,
            in_progress=0,
            failed=0,
            repositories_transferred=1,
            repositories_kept=0,
            apps_removed=1,
            databases_copied=1,
            databases_deleted=1,
        ),
        teams=[row],
        periods={},
    )
    lines = report_csv(out).splitlines()
    assert lines[0] == "team,environment,repository,transferred_to,app,database,finished,errors"
    assert lines[1].startswith("'=HYPERLINK(1)")
