"""Team repository hardening (threat model F-03, F-07) end to end on a real database, with the
fake GitHub over HTTP and the in-memory Kubernetes API (which binds a token to its
ServiceAccount's uid like the real API server; the real one is proven in
``tests/db/k8s_hardening``).

* F-03: someone who leaves the team, or is removed, loses the deploy credential as well as the
  repository: once their access is gone the sync job recreates the namespace's ``deploy``
  ServiceAccount, so a ``PC_KUBECONFIG`` they copied stops working, and writes a fresh one to
  the main-only ``live`` environment.
* F-07: a copy of the template that GitHub already has under the team's name is used only if it
  is our own lost creation, and then everyone on it who isn't on the team is removed. Anyone
  else's copy is refused with a message for the manager.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from pathcreators import outbox
from pathcreators.team_repos.models import TeamRepoCollaborator
from pathcreators.team_repos.sync import teams_to_sync
from tests.db._auth_support import AuthHarness
from tests.db.test_intake_api import (  # noqa: F401 - pytest fixtures
    LEADER,
    MAYA,
    SAM,
    auth,
    people,
)
from tests.db.test_team_repository import (  # noqa: F401 - pytest fixtures
    TEMPLATE,
    World,
    _no_local_orchestrator,
    accept_invitation,
    audit_actions,
    fake_github,
    kubeconfig_token,
    make_world,
    quiet_outbox,
    set_repo,
    wait_for_delivery,
)
from tests.db.test_teams_api import People, _db, send
from tests.fakes.github import FakeGitHub


@pytest.fixture
def gh(tmp_path: Path) -> Iterator[FakeGitHub]:
    with fake_github(tmp_path) as fake:
        yield fake


@pytest.fixture
async def world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[World]:
    async for w in make_world(auth, people, gh, monkeypatch):
        yield w


async def remove_maya(w: World) -> None:
    leader = await w.as_(LEADER)
    maya_id = w.members(await w.overview())["Maya"]["user_id"]
    removed = await send(leader, "DELETE", f"/api/teams/{w.team_id}/members/{maya_id}")
    assert removed.status_code in (200, 204), removed.text
    await outbox.drain(await _db(w.auth))  # team.member_removed


def run_variables(w: World, name: str) -> dict[str, str]:
    with w.gh.control() as c:
        found: dict[str, str] = c.get(f"/_fake/repos/{w.gh.org}/{name}/actions").json()["variables"]
    return found


def environment_secrets(w: World, name: str, **params: str) -> dict[str, str]:
    with w.gh.control() as c:
        found: dict[str, str] = c.get(
            f"/_fake/repos/{w.gh.org}/{name}/actions", params=params
        ).json()["secrets"]
    return found


# --- F-03 ----------------------------------------------------------------------------------------


async def test_a_member_who_leaves_loses_the_deploy_credential(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    row = await w.repo_row()
    # Maya, a collaborator, could read PC_KUBECONFIG from a run on main and keep a copy.
    copied = await kubeconfig_token(w, row.name)
    assert w.k8s.token_valid(copied)

    await remove_maya(w)
    assert (await w.repo_row()).deploy_rotation_requested_at is not None
    await w.repo_part.sync_job(w.orch)

    assert "maya-makes" not in gh.state.get_repo(gh.org, row.name).collaborators
    assert not w.k8s.token_valid(copied)  # her copy no longer reaches the namespace
    fresh = await kubeconfig_token(w, row.name)
    assert fresh != copied
    assert w.k8s.token_valid(fresh)  # the team's deploys carry on
    assert environment_secrets(w, row.name) == {}  # still never repository-wide
    assert run_variables(w, row.name)["PC_DEPLOY_ENVIRONMENT"] == "live"
    after = await w.repo_row()
    assert after.deploy_rotation_requested_at is None
    assert after.deploy_token_expires_at is not None
    assert "team_repository.deploy_credential_rotated" in await audit_actions(w.auth, w.team_id)
    assert await teams_to_sync(await _db(w.auth)) == []  # nothing more to do


async def test_a_refused_removal_doesnt_hold_the_rotation_up(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """GitHub refuses to remove Maya: the credential is replaced anyway, so every copy taken
    so far dies now (hers included), with a warning and an audit that she still has access.
    Once the retried removal succeeds, it is replaced again: she could have read the one in
    between."""
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    row = await w.repo_row()
    copied = await kubeconfig_token(w, row.name)

    await remove_maya(w)
    gh.fail_next("forbidden", path_prefix=f"/repos/{row.full_name}/collaborators/", method="DELETE")
    await w.repo_part.sync_job(w.orch)
    assert "maya-makes" in gh.state.get_repo(gh.org, row.name).collaborators
    assert not w.k8s.token_valid(copied)
    between = await kubeconfig_token(w, row.name)
    assert w.k8s.token_valid(between)
    assert (await w.repo_row()).deploy_rotation_requested_at is None
    assert "team_repository.rotated_with_access_left" in await audit_actions(w.auth, w.team_id)
    assert "team_repos.deploy_credential_rotated_with_access_left" in caplog.text
    assert await teams_to_sync(await _db(w.auth)) == []  # waiting for the removal's retry

    async with (await _db(w.auth)).session() as db:
        for r in (await db.scalars(select(TeamRepoCollaborator))).all():
            r.retry_at = datetime.now(UTC)
        await db.commit()
    await w.repo_part.sync_job(w.orch)
    assert "maya-makes" not in gh.state.get_repo(gh.org, row.name).collaborators
    assert not w.k8s.token_valid(between)
    assert w.k8s.token_valid(await kubeconfig_token(w, row.name))
    assert (await w.repo_row()).deploy_rotation_requested_at is None


async def withdraw(w: World, *, env_state: str) -> None:
    """The team is withdrawn while its environment is in ``env_state`` (no outbox event: the
    sync job's own look at the team does the removal)."""
    async with (await _db(w.auth)).session() as db:
        await db.execute(
            text("UPDATE teams SET status = 'withdrawn', withdrawn_at = now() WHERE id = :t"),
            {"t": uuid.UUID(w.team_id)},
        )
        await db.execute(
            text("UPDATE team_environments SET state = :s WHERE team_id = :t"),
            {"s": env_state, "t": uuid.UUID(w.team_id)},
        )
        await db.commit()


async def test_a_team_withdrawn_during_its_event_loses_the_deploy_credential(
    world: World,
) -> None:
    """After the event started the namespace outlives a withdrawal (the close policy removes
    it), so the members' removal also replaces the credential they could have copied."""
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    row = await w.repo_row()
    copied = await kubeconfig_token(w, row.name)

    await withdraw(w, env_state="active")
    await w.repo_part.sync_job(w.orch)
    assert gh.state.get_repo(gh.org, row.name).collaborators == {}
    assert not w.k8s.token_valid(copied)
    assert (await w.repo_row()).deploy_rotation_requested_at is None
    assert "team_repository.deploy_credential_rotated" in await audit_actions(w.auth, w.team_id)


async def test_a_team_withdrawn_before_its_event_has_nothing_to_rotate(world: World) -> None:
    """Before the event the namespace, and the deploy identity with it, goes with the
    environment: the removal asks for no rotation into a namespace being deleted."""
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    row = await w.repo_row()
    copied = await kubeconfig_token(w, row.name)

    await withdraw(w, env_state="ready")
    await w.repo_part.sync_job(w.orch)
    assert gh.state.get_repo(gh.org, row.name).collaborators == {}
    assert w.k8s.token_valid(copied)  # dies with the namespace, not by rotation
    assert (await w.repo_row()).deploy_rotation_requested_at is None
    assert "team_repository.deploy_credential_rotated" not in await audit_actions(w.auth, w.team_id)


# --- F-07 ----------------------------------------------------------------------------------------


async def preexisting_copy(w: World, name: str, *, description: str = "") -> None:
    """``name`` is already on GitHub, made from the template (by an org member, another
    environment sharing the org, or our own attempt whose reply was lost), with an admin who
    isn't on the team and a friend of theirs invited."""
    gh = w.gh
    gh.add_user("mallory-pcdemo-x9")
    gh.add_user("mallorys-friend")
    await w.github.create_repo_from_template(
        name, template=TEMPLATE, description=description, private=True
    )
    copy = gh.state.get_repo(gh.org, name)
    copy.collaborators["mallory-pcdemo-x9"] = "admin"
    gh.state.add_collaborator(copy, "mallorys-friend", "push", "mallory-pcdemo-x9")


async def test_someone_elses_copy_of_the_template_is_refused(world: World) -> None:
    w, gh = world, world.gh
    name = (await w.overview())["suggested_name"]
    # Even one that copies our description: it can't know the attempt's nonce.
    await preexisting_copy(w, name, description="Lumen at Build Night, made with PathCreators")
    await w.create(name)
    await w.run_job()

    assert (await w.env()).state == "failed"
    error = (await w.overview(SAM))["error"]
    assert "didn't create it for this team" in error
    assert "delete or rename it" in error
    row = await w.repo_row()
    assert row.github_id is None  # never recorded as the team's
    copy = gh.state.get_repo(gh.org, name)
    assert copy.environments == {}  # no deploy credential was written into it
    assert copy.actions_secrets == {}
    assert {i.invitee for i in gh.state.invitations.values()} == {"mallorys-friend"}
    assert "team_repository.adoption_refused" in await audit_actions(w.auth, w.team_id)


async def test_a_copy_without_our_attempts_nonce_is_refused_on_a_retry(world: World) -> None:
    """Our earlier attempt for the name is recorded, but the repository there doesn't carry
    that attempt's nonce: someone else made it (before, or while our reply was lost)."""
    w = world
    name = (await w.overview())["suggested_name"]
    await preexisting_copy(w, name, description="made with PathCreators (ref 0000000000000000)")
    await w.create(name)
    await set_repo(w, last_attempted_name=name, last_attempt_nonce="1f2e3d4c5b6a7980")
    await w.run_job()
    assert (await w.env()).state == "failed"
    assert (await w.repo_row()).github_id is None


async def test_our_own_lost_creation_is_adopted_without_strangers(world: World) -> None:
    """An earlier attempt asked GitHub for the name and lost the reply; the repository GitHub
    made carries that attempt's nonce. It is ours: adopted, and everyone on it who isn't on the
    team goes."""
    w, gh = world, world.gh
    name = (await w.overview())["suggested_name"]
    await w.create(name)
    nonce = "1f2e3d4c5b6a7980"
    await set_repo(w, last_attempted_name=name, last_attempt_nonce=nonce)
    await preexisting_copy(w, name, description=f"Lumen, made with PathCreators (ref {nonce})")
    gh.state.get_repo(gh.org, name).collaborators["maya-makes"] = "push"  # on the team: stays
    await w.run_job()

    assert (await w.env()).state == "ready"
    row = await w.repo_row()
    copy = gh.state.get_repo(gh.org, name)
    assert row.github_id == copy.id
    assert set(copy.collaborators) == {"maya-makes"}
    invited = {i.invitee for i in gh.state.invitations.values() if i.repo == copy.full_name}
    assert invited == {"lena-leads"}  # the stranger's invitation is gone, the leader's sent
    assert set(environment_secrets(w, name, environment="live")) == {"PC_KUBECONFIG"}
    assert "team_repository.adopted" in await audit_actions(w.auth, w.team_id)


async def test_a_new_repository_carries_the_attempts_nonce(world: World) -> None:
    w, gh = world, world.gh
    await w.create()
    await w.run_job()
    row = await w.repo_row()
    assert row.last_attempt_nonce
    description = gh.state.get_repo(gh.org, row.name).description or ""
    assert description.endswith(f"(ref {row.last_attempt_nonce})")


# --- F-03 and PATHCREATORS_GITHUB_ENVIRONMENTS (R-08) -------------------------------------------


@pytest.fixture
async def free_world(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[World]:
    """ADR-004's GitHub Free org (no private-repo environments), in the default mode ``off``."""
    gh.state.limits.environments_on_private_repos = False
    async for w in make_world(auth, people, gh, monkeypatch, environments="off"):
        yield w


async def test_mode_off_keeps_the_secret_repository_wide_and_rotates_it(
    free_world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from pathcreators.team_repos import sync

    monkeypatch.setattr(sync, "_ORGS_WARNED", set())
    w, gh = free_world, free_world.gh
    await w.create()
    await w.run_job()
    assert (await w.env()).state == "ready"  # Free never blocks a team
    row = await w.repo_row()
    assert row.deploy_secret_scope == "repository"
    copy = gh.state.get_repo(gh.org, row.name)
    assert copy.environments == {}  # never asked: the mode decides, not GitHub's answer
    # No PC_DEPLOY_ENVIRONMENT: the template's job names no environment (nothing for GitHub
    # Free to refuse) and the run gets the repository's secret, so the deploy works.
    assert "PC_DEPLOY_ENVIRONMENT" not in run_variables(w, row.name)
    assert set(environment_secrets(w, row.name)) == {"PC_KUBECONFIG"}
    warning = (await w.overview(SAM))["deploy_secret_warning"]
    assert "repository-wide" in warning
    assert "PATHCREATORS_GITHUB_ENVIRONMENTS=off" in warning
    assert (await w.overview(LEADER))["deploy_secret_warning"] is None  # managers only

    # Rotation on leave still applies.
    accept_invitation(gh, "maya-makes")
    await w.deliver(await wait_for_delivery(gh, "member", "added"))
    copied = await kubeconfig_token(w, row.name)
    await remove_maya(w)
    await w.repo_part.sync_job(w.orch)
    assert not w.k8s.token_valid(copied)
    fresh = await kubeconfig_token(w, row.name)
    assert w.k8s.token_valid(fresh)
    assert set(environment_secrets(w, row.name)) == {"PC_KUBECONFIG"}  # still repository-wide
    assert caplog.text.count("team_repos.deploy_secret_repository_wide") == 1  # once per org

    # The org moves to GitHub Team and the mode to required: the next renewal puts it in the
    # main-only environment and deletes the repository-wide copy.
    gh.state.limits.environments_on_private_repos = True
    w.repo_part.worker.environments = "required"
    await set_repo(w, deploy_token_expires_at=datetime.now(UTC) + timedelta(hours=1))
    await w.repo_part.renew_job(w.orch)
    assert (await w.repo_row()).deploy_secret_scope == "environment"
    assert environment_secrets(w, row.name) == {}
    assert set(environment_secrets(w, row.name, environment="live")) == {"PC_KUBECONFIG"}
    assert run_variables(w, row.name)["PC_DEPLOY_ENVIRONMENT"] == "live"
    assert (await w.overview(SAM))["deploy_secret_warning"] is None


async def test_mode_required_on_a_free_org_is_a_visible_setup_failure(
    auth: AuthHarness,  # noqa: F811
    people: People,  # noqa: F811
    gh: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``required`` never falls back: GitHub's refusal stops the part with a setup error the
    manager sees, and no deploy credential is written anywhere."""
    gh.state.limits.environments_on_private_repos = False
    async for w in make_world(auth, people, gh, monkeypatch, max_attempts=1):
        await w.create()
        await w.run_job()
        assert (await w.env()).state == "failed"
        error = (await w.overview(SAM))["error"]
        assert "main-only deploy environment (403)" in error
        assert "PATHCREATORS_GITHUB_ENVIRONMENTS=required" in error
        row = await w.repo_row()
        copy = gh.state.get_repo(gh.org, row.name)
        assert copy.actions_secrets == {}
        assert copy.environments == {}
