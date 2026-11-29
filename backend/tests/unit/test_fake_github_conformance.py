"""The fake GitHub's JSON matches GitHub's documented shapes for what it serves.

githubkit's models are generated from GitHub's REST description
(https://github.com/github/rest-api-description). Each shape must validate (all required
fields, right types) and must not carry keys the description doesn't define. So a test that
passes against the fake is talking to something GitHub-shaped.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from githubkit import webhooks as gh_webhooks
from githubkit.versions.v2022_11_28 import models as m
from pydantic import BaseModel

from tests.fakes.github.gitstore import GitStore
from tests.fakes.github.shapes import Shapes, error_body
from tests.fakes.github.state import FakeGitHubState, now
from tests.fakes.github.testing import generate_app_key, seed

ORG = "faithtech-sandbox"
ROOT = "http://127.0.0.1:9"


def unknown_keys(sent: Any, kept: Any, path: str = "$") -> list[str]:
    """Keys present in ``sent`` that the model dropped (it doesn't define them)."""
    out: list[str] = []
    if isinstance(sent, dict) and isinstance(kept, dict):
        for k, v in sent.items():
            if k not in kept:
                out.append(f"{path}.{k}")
            else:
                out += unknown_keys(v, kept[k], f"{path}.{k}")
    elif isinstance(sent, list) and isinstance(kept, list):
        for i, (a, b) in enumerate(zip(sent, kept, strict=False)):
            out += unknown_keys(a, b, f"{path}[{i}]")
    return out


def conforms(model: type[BaseModel], data: dict[str, Any]) -> None:
    obj = model.model_validate(data)
    extra = unknown_keys(data, obj.model_dump(by_alias=True, exclude_unset=True, mode="json"))
    assert not extra, f"{model.__name__}: keys not in GitHub's schema: {extra}"


def without_variables(shape: dict[str, Any]) -> dict[str, Any]:
    """The App's "Variables" permission (``actions_variables``, needed for Actions variables,
    E07.S2) is what GitHub's App settings and docs use, but the REST description's
    app-permissions schema doesn't list it yet; everything else must still match.
    Confirm at go-live with one real installation (ADR-004)."""
    perms = dict(shape["permissions"])
    assert perms.pop("actions_variables") == "write"
    return {**shape, "permissions": perms}


@pytest.fixture
def world(tmp_path: Path) -> tuple[Shapes, FakeGitHubState, int]:
    state = FakeGitHubState()
    _, public = generate_app_key()
    inst_id = seed(
        state,
        GitStore(tmp_path / "git"),
        org=ORG,
        public_key_pem=public,
        webhook_url=None,
        webhook_secret="test-only",
        template_dir=None,
    )
    state.add_user("octo-builder", name="Octo Builder")
    return Shapes(state, ROOT), state, inst_id


def test_archived_and_transferred_repository_shapes(
    world: tuple[Shapes, FakeGitHubState, int],
) -> None:
    """E13.S2: an archived repository, and one transferred to a person (no organization)."""
    sh, st, _ = world
    repo = st.add_repo(ORG, "team-y", private=True)
    repo.archived = True
    archived = sh.full_repository(repo)
    conforms(m.FullRepository, archived)
    assert archived["archived"] is True
    st.request_transfer(repo, "octo-builder")
    moved = sh.full_repository(repo)
    conforms(m.FullRepository, moved)
    assert moved["owner"]["login"] == "octo-builder"
    assert "organization" not in moved


def test_rest_shapes(world: tuple[Shapes, FakeGitHubState, int]) -> None:
    sh, st, inst_id = world
    assert st.app
    inst = st.installations[inst_id]
    template = st.add_repo(ORG, "pathcreators-template", is_template=True)
    repo = st.add_repo(ORG, "team-x", private=True)
    repo.template_full_name = template.full_name
    user = st.get_user("octo-builder")
    inv = st.add_collaborator(repo, "octo-builder", "push", "pathcreators[bot]")
    assert inv

    conforms(m.Installation, without_variables(sh.installation(inst, st.app)))
    conforms(
        m.InstallationToken,
        without_variables(sh.installation_token(st.issue_installation_token(inst.id))),
    )
    conforms(m.PublicUser, sh.public_user(user))
    conforms(m.FullRepository, sh.full_repository(repo))
    conforms(m.MinimalRepository, sh.minimal_repository(repo))
    conforms(m.RepositoryInvitation, sh.invitation(inv))
    conforms(m.Collaborator, sh.collaborator(user, "push"))
    conforms(m.ActionsPublicKey, sh.actions_public_key(repo))
    repo.actions_variables["PC_IMAGE"] = ("ghcr.io/x/team-x", now(), now())
    conforms(m.ActionsVariable, sh.actions_variable(repo, "PC_IMAGE"))
    conforms(
        m.Commit,
        sh.commit(
            repo,
            "a" * 40,
            "Initial commit",
            "PathCreators",
            "pc@example.invalid",
            "2026-11-29T00:00:00+00:00",
            [],
        ),
    )
    conforms(m.BasicError, error_body(404, "Not Found"))
    conforms(
        m.ValidationError,
        error_body(
            422, "Validation Failed", [{"resource": "Repository", "code": "custom", "message": "x"}]
        ),
    )
    conforms(m.PublicUser, sh.public_user(st.rename_user("octo-builder", "octo-renamed")))


@pytest.mark.parametrize("action", ["added", "removed"])
def test_member_webhook_shapes(world: tuple[Shapes, FakeGitHubState, int], action: str) -> None:
    sh, st, inst_id = world
    repo = st.add_repo(ORG, "team-y")
    user = st.get_user("octo-builder")
    payload = sh.member_event(
        action, repo, user, user, st.installations[inst_id], "push" if action == "added" else None
    )
    models: dict[str, type[BaseModel]] = {
        "added": m.WebhookMemberAdded,
        "removed": m.WebhookMemberRemoved,
    }
    model = models[action]
    conforms(model, payload)
    assert type(gh_webhooks.parse_obj("member", payload)) is model


@pytest.mark.parametrize("action", ["member_added", "member_removed", "member_invited"])
def test_organization_webhook_shapes(
    world: tuple[Shapes, FakeGitHubState, int], action: str
) -> None:
    sh, st, inst_id = world
    org = st.get_org(ORG)
    user = st.get_user("octo-builder")
    payload = sh.organization_event(action, org, user, user, st.installations[inst_id])
    models: dict[str, type[BaseModel]] = {
        "member_added": m.WebhookOrganizationMemberAdded,
        "member_removed": m.WebhookOrganizationMemberRemoved,
        "member_invited": m.WebhookOrganizationMemberInvited,
    }
    model = models[action]
    conforms(model, payload)


def test_a_renamed_login_is_free_and_the_id_is_kept(
    world: tuple[Shapes, FakeGitHubState, int],
) -> None:
    _, st, _ = world
    before = st.get_user("octo-builder")
    after = st.rename_user("octo-builder", "octo-renamed")
    assert after.id == before.id
    assert st.get_account_by_id(before.id).login == "octo-renamed"
    taken = st.add_user("octo-builder")
    assert taken.id != before.id
