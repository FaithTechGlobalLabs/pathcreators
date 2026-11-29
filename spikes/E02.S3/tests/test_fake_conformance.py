"""The fake's JSON matches GitHub's documented shapes for every endpoint and webhook it serves.

githubkit's models are generated from GitHub's REST description
(https://github.com/github/rest-api-description). Each shape must validate (all required
fields, right types) and must not carry keys the description doesn't define.
"""

from __future__ import annotations

from typing import Any

import pytest
from githubkit import webhooks as gh_webhooks
from githubkit.versions.v2022_11_28 import models as m
from pydantic import BaseModel

from fakegithub.shapes import Shapes, error_body
from tests.conftest import Env


def unknown_keys(sent: Any, kept: Any, path: str = "$") -> list[str]:
    """Keys present in ``sent`` that the model dropped (i.e. it doesn't define them)."""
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


def conforms(model: type[BaseModel], data: dict) -> None:
    obj = model.model_validate(data)
    extra = unknown_keys(data, obj.model_dump(by_alias=True, exclude_unset=True, mode="json"))
    assert not extra, f"{model.__name__}: keys not in GitHub's schema: {extra}"


@pytest.fixture
def shapes(env: Env) -> tuple[Shapes, Env]:
    st = env.gh.state
    st.add_user("octo-builder", name="Octo Builder")
    return Shapes(st, env.gh.root_url), env


def test_rest_shapes(shapes: tuple[Shapes, Env]) -> None:
    sh, env = shapes
    st = env.gh.state
    assert st.app
    inst = st.installations[env.gh.installation_id]
    template = st.get_repo(env.gh.org, "pathcreators-template")
    repo = st.add_repo(env.gh.org, "team-x", private=True)
    repo.template_full_name = template.full_name
    user = st.get_user("octo-builder")
    inv = st.add_collaborator(repo, "octo-builder", "push", "pathcreators[bot]")
    assert inv

    conforms(m.Installation, sh.installation(inst, st.app))
    conforms(m.InstallationToken, sh.installation_token(st.issue_installation_token(inst.id)))
    conforms(m.PublicUser, sh.public_user(user))
    conforms(m.FullRepository, sh.full_repository(repo))
    conforms(m.RepositoryInvitation, sh.invitation(inv))
    conforms(m.Collaborator, sh.collaborator(user, "push"))
    conforms(m.ActionsPublicKey, sh.actions_public_key(repo))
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


@pytest.mark.parametrize("action", ["added", "removed"])
def test_member_webhook_shapes(shapes: tuple[Shapes, Env], action: str) -> None:
    sh, env = shapes
    st = env.gh.state
    repo = st.get_repo(env.gh.org, "pathcreators-template")
    user = st.get_user("octo-builder")
    payload = sh.member_event(
        action,
        repo,
        user,
        user,
        st.installations[env.gh.installation_id],
        "push" if action == "added" else None,
    )
    model = {"added": m.WebhookMemberAdded, "removed": m.WebhookMemberRemoved}[action]
    conforms(model, payload)
    assert type(gh_webhooks.parse_obj("member", payload)) is model


@pytest.mark.parametrize("action", ["member_added", "member_removed", "member_invited"])
def test_organization_webhook_shapes(shapes: tuple[Shapes, Env], action: str) -> None:
    sh, env = shapes
    st = env.gh.state
    org = st.get_org(env.gh.org)
    user = st.get_user("octo-builder")
    payload = sh.organization_event(
        action, org, user, user, st.installations[env.gh.installation_id]
    )
    model = {
        "member_added": m.WebhookOrganizationMemberAdded,
        "member_removed": m.WebhookOrganizationMemberRemoved,
        "member_invited": m.WebhookOrganizationMemberInvited,
    }[action]
    conforms(model, payload)
