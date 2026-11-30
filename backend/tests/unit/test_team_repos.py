"""E07.S2 units without a database: repository names, the deploy wiring, the webhook signature
and events, and the starter template (``templates/team-repo``) agreeing with what the platform
writes into each repository."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import secrets
import ssl
import stat
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote

import pytest
import yaml

from pathcreators.integrations.github import InMemoryGitHubClient
from pathcreators.integrations.github.webhooks import (
    BadPayloadError,
    BadSignatureError,
    CollaboratorEvent,
    OrgMembershipEvent,
    parse_event,
    sign,
    verify_signature,
)
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.orchestrator.framework import EnvironmentSpec
from pathcreators.settings import get_settings
from pathcreators.team_repos.models import TeamRepository
from pathcreators.team_repos.names import RepoNameError, clean_name, suggest_name, with_suffix
from pathcreators.team_repos.registry import (
    GitHubAppPullCredentials,
    NoPullCredentials,
    PullCredentials,
    pull_credentials,
    pull_secret,
)
from pathcreators.team_repos.settings import TeamRepoSettings
from pathcreators.team_repos.sync import (
    DEPLOY_BRANCH,
    ENVIRONMENT_VARIABLE,
    SECRET_KUBECONFIG,
    VARIABLES,
    RepositoryWorker,
    deploy_variables,
)
from tests.fakes.github.gitstore import GitStore
from tests.fakes.github.shapes import Shapes
from tests.fakes.github.state import FakeGitHubState
from tests.fakes.github.testing import generate_app_key, seed

TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "team-repo"
TEAM_ID = uuid.UUID("3f2a9c1e-0000-4000-8000-000000000001")


# --- names --------------------------------------------------------------------------------------


def test_the_suggestion_is_readable_and_keyed_by_the_team() -> None:
    assert suggest_name(event_name="Build Night #1", team_name="Lumen", team_id=TEAM_ID) == (
        "build-night-1-lumen-3f2a9c"
    )
    # Slug pairs that would collide on their own differ by the key.
    a = suggest_name(event_name="bn1", team_name="x-lumen", team_id=uuid.uuid4())
    b = suggest_name(event_name="bn1-x", team_name="lumen", team_id=uuid.uuid4())
    assert a != b
    assert suggest_name(event_name="🎉", team_name="✨", team_id=TEAM_ID) == "3f2a9c"
    long = suggest_name(event_name="e" * 80, team_name="t" * 80, team_id=TEAM_ID)
    assert clean_name(long) == long  # always a valid name


@pytest.mark.parametrize(
    ("raw", "clean"),
    [(" BN1-Lumen ", "bn1-lumen"), ("abc", "abc"), ("a1-b2-c3", "a1-b2-c3")],
)
def test_names_the_leader_may_use(raw: str, clean: str) -> None:
    assert clean_name(raw) == clean


@pytest.mark.parametrize(
    "raw",
    ["", "ab", "has space", "-lead", "trail-", "two--hyphens", "dots.too", "é-accent", "a" * 61],
)
def test_names_that_are_refused(raw: str) -> None:
    with pytest.raises(RepoNameError):
        clean_name(raw)


def test_reserved_names_and_suffixes() -> None:
    with pytest.raises(RepoNameError, match="kept for PathCreators"):
        clean_name("pathcreators-template", reserved=frozenset({"pathcreators-template"}))
    assert with_suffix("bn1-lumen", 2) == "bn1-lumen-2"
    assert len(with_suffix("a" * 60, 9)) == 60


# --- deploy wiring ------------------------------------------------------------------------------


def spec() -> EnvironmentSpec:
    return EnvironmentSpec(
        environment_id=uuid.uuid4(),
        team_id=TEAM_ID,
        event_id=uuid.uuid4(),
        team_name="Lumen Team",
        event_name="Build Night 1",
        namespace="team-build-night-lumen-team-3f2a",
        database_name="t_build_night_lumen_team_3f2a",
    )


def test_deploy_variables_default_to_the_team_repositorys_own_package() -> None:
    values = deploy_variables(
        TeamRepoSettings(), org="FaithTech-Builds", repo="bn1-lumen", spec=spec()
    )
    assert set(values) == set(VARIABLES)
    assert values["PC_IMAGE"] == "ghcr.io/faithtech-builds/bn1-lumen"
    assert values["PC_IMAGE_PULL"] == values["PC_IMAGE"]
    assert values["PC_TEAM"] == "lumen-team"
    assert values["PC_NAMESPACE"] == spec().namespace
    assert values["PC_APP_HOST"] == "lumen-team.build-night-1.apps.pathcreators.localtest.me"


def test_deploy_variables_for_the_local_registry() -> None:
    settings = TeamRepoSettings(
        team_repo_image_registry="127.0.0.1:59021/teams",
        team_repo_image_pull_registry="k3d-pc-e01s2-registry:5000/teams",
        team_repo_apps_domain="apps.example.test",
    )
    values = deploy_variables(settings, org="x", repo="bn1-lumen", spec=spec())
    assert values["PC_IMAGE"] == "127.0.0.1:59021/teams/bn1-lumen"
    assert values["PC_IMAGE_PULL"] == "k3d-pc-e01s2-registry:5000/teams/bn1-lumen"


def test_deploy_variables_carry_the_claimed_address_and_where_to_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """E07.S4: PC_APP_HOST is the hostname the web_address part claimed (a numbered team label
    on a collision), PC_API_URL is PathCreators' public address."""
    monkeypatch.setenv("PATHCREATORS_AUTH_PUBLIC_BASE_URL", "https://pathcreators.example.org/")
    get_settings.cache_clear()
    try:
        settings = TeamRepoSettings(team_repo_apps_domain="apps.example.test")
        values = deploy_variables(
            settings, org="x", repo="r", spec=spec(), host="lumen-2.bn1.apps.example.test"
        )
        assert values["PC_APP_HOST"] == "lumen-2.bn1.apps.example.test"
        assert values["PC_API_URL"] == "https://pathcreators.example.org"
        assert set(values) == set(VARIABLES)
        override = TeamRepoSettings(team_repo_api_url="https://api.example.org")
        assert deploy_variables(override, org="x", repo="r", spec=spec())["PC_API_URL"] == (
            "https://api.example.org"
        )
    finally:
        get_settings.cache_clear()


# --- webhooks -----------------------------------------------------------------------------------


def test_signatures_are_checked_strictly() -> None:
    body = b'{"action":"added"}'
    verify_signature("s3cret", body, sign("s3cret", body))
    for header in (
        None,
        "",
        "sha256=",
        "sha256=" + "0" * 63,
        "sha256=" + "G" * 64,
        "SHA256=" + sign("s3cret", body)[7:],
        sign("s3cret", body)[7:],
        sign("other", body),
        sign("s3cret", body + b"x"),
        "sha256=" + "é" * 64,
    ):
        with pytest.raises(BadSignatureError):
            verify_signature("s3cret", body, header)
    with pytest.raises(BadSignatureError):
        verify_signature("", body, sign("", body))  # no secret: nothing is trusted


def test_member_and_organization_events_are_parsed(tmp_path: Path) -> None:
    import json

    state = FakeGitHubState()
    _, public = generate_app_key()
    inst_id = seed(
        state,
        GitStore(tmp_path / "git"),
        org="faithtech-sandbox",
        public_key_pem=public,
        webhook_url=None,
        webhook_secret="x",
        template_dir=None,
    )
    shapes = Shapes(state, "http://127.0.0.1:9")
    repo = state.add_repo("faithtech-sandbox", "bn1-lumen")
    user = state.add_user("maya-makes")
    inst = state.installations[inst_id]
    added = shapes.member_event("added", repo, user, user, inst, "push")
    event = parse_event("member", json.dumps(added).encode())
    assert event == CollaboratorEvent(
        "accepted", "faithtech-sandbox/bn1-lumen", repo.id, "maya-makes", user.id, "write", inst_id
    )
    removed = shapes.member_event("removed", repo, user, user, inst, None)
    assert isinstance(parse_event("member", json.dumps(removed).encode()), CollaboratorEvent)
    org = shapes.organization_event(
        "member_added", state.get_org("faithtech-sandbox"), user, user, inst
    )
    parsed = parse_event("organization", json.dumps(org).encode())
    assert isinstance(parsed, OrgMembershipEvent)
    assert parsed.user_id == user.id
    assert parse_event("push", b"{}") is None
    with pytest.raises(BadPayloadError):
        parse_event("member", b'{"action": "added"}')


# --- the starter template -----------------------------------------------------------------------


def test_the_template_has_the_promised_files() -> None:
    for path in (
        "README.md",
        "CLAUDE.md",
        "docs/PLAN.md",
        "Dockerfile",
        "requirements.txt",
        "app/main.py",
        "app/db.py",
        "app/page.html",
        "deploy/deploy.sh",
        "deploy/k8s/app.yaml",
        ".github/workflows/deploy.yml",
        ".gitignore",
    ):
        assert (TEMPLATE / path).is_file(), path
    assert os.stat(TEMPLATE / "deploy/deploy.sh").st_mode & stat.S_IXUSR


def test_the_workflow_reads_exactly_what_the_platform_writes() -> None:
    text = (TEMPLATE / ".github/workflows/deploy.yml").read_text()
    workflow = yaml.safe_load(text)
    assert workflow[True]["push"]["branches"] == [DEPLOY_BRANCH]  # "on:" parses as True
    # F-03: the one job runs in the main-only environment that holds PC_KUBECONFIG.
    assert list(workflow["jobs"]) == ["deploy"]
    # F-03: the one job runs in the environment PC_DEPLOY_ENVIRONMENT names: "live" in mode
    # required, unset (no environment at all) in mode off.
    assert workflow["jobs"]["deploy"]["environment"] == f"${{{{ vars.{ENVIRONMENT_VARIABLE} }}}}"
    assert workflow["permissions"] == {"contents": "read"}
    # Only the deploy job may push its package and ask for an identity token (the deploy-status
    # report proves which repository it is, E07.S4, ADR-014).
    assert workflow["jobs"]["deploy"]["permissions"] == {
        "contents": "read",
        "packages": "write",
        "id-token": "write",
    }
    secrets = set(re.findall(r"secrets\.([A-Z_]+)", text)) - {"GITHUB_TOKEN"}
    variables = set(re.findall(r"vars\.([A-Z_]+)", text))
    assert secrets == {SECRET_KUBECONFIG}
    # The namespace is in the kubeconfig; the environment's name is written with the secret.
    assert variables == set(VARIABLES) - {"PC_NAMESPACE"} | {ENVIRONMENT_VARIABLE}
    deploy = (TEMPLATE / "deploy/deploy.sh").read_text()
    for name in ("PC_KUBECONFIG", "PC_IMAGE", "PC_IMAGE_PULL", "PC_TEAM"):
        assert name in deploy


def test_the_supply_chain_is_pinned() -> None:
    workflow = (TEMPLATE / ".github/workflows/deploy.yml").read_text()
    uses = re.findall(r"uses:\s*(\S+)(.*)", workflow)
    assert uses
    for ref, comment in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref  # a commit, not a tag
        assert re.search(r"# v\d+\.\d+\.\d+", comment), comment  # which release it is
    dockerfile = (TEMPLATE / "Dockerfile").read_text()
    [base] = re.findall(r"^FROM\s+(\S+)", dockerfile, re.M)
    assert re.fullmatch(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", base), base


def test_the_app_manifest_follows_the_platform_rules() -> None:
    docs = list(yaml.safe_load_all((TEMPLATE / "deploy/k8s/app.yaml").read_text()))
    deployment, service = docs
    assert (deployment["kind"], deployment["metadata"]["name"]) == ("Deployment", "web")
    assert (service["kind"], service["metadata"]["name"]) == ("Service", "web")
    pod = deployment["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["imagePullSecrets"] == [{"name": "ghcr-pull"}]
    assert pod["nodeSelector"] == {"pathcreators.io/pool": "teams"}
    assert pod["securityContext"]["runAsNonRoot"] is True
    [container] = pod["containers"]
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["image"] == "${IMAGE}"  # by digest, filled in by deploy.sh
    env = {e["name"]: e for e in container["env"]}
    assert env["DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {
        "name": "team-db",
        "key": "database_url",
    }
    assert container["readinessProbe"]["httpGet"]["path"] == "/healthz"


def load_template_module(name: str) -> ModuleType:
    spec_ = importlib.util.spec_from_file_location(
        f"team_repo_{name}", TEMPLATE / "app" / f"{name}.py"
    )
    assert spec_ is not None
    assert spec_.loader is not None
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    return module


def test_the_app_verifies_the_database_certificate(monkeypatch: pytest.MonkeyPatch) -> None:
    db = load_template_module("db")
    context = db.ssl_context("verify-full", None)
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname is True
    assert context.verify_mode == ssl.CERT_REQUIRED
    password = secrets.token_hex(6) + "@x"  # generated; "@" must survive the URL encoding
    url = f"postgresql://t_role:{quote(password)}@teams-db.example:5432/t_db?sslmode=verify-full"
    parsed = db.connection_settings(url)
    assert (parsed["user"], parsed["password"], parsed["host"], parsed["database"]) == (
        "t_role",
        password,
        "teams-db.example",
        "t_db",
    )
    assert parsed["ssl_context"].check_hostname is True
    for unsafe in ("require", "prefer", None):
        with pytest.raises(ValueError, match="verify-full"):
            db.ssl_context(unsafe, None)
    assert db.ssl_context("disable", None) is None  # a database on your own laptop
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(db.DatabaseNotConfigured):
        db.connect()


# --- credential renewal and the pull Secret -----------------------------------------------------


NOW = datetime(2030, 3, 1, 12, 0, tzinfo=UTC)


def worker(pull: PullCredentials | None = None) -> RepositoryWorker:
    return RepositoryWorker(
        InMemoryGitHubClient(),
        FakeKubernetesApi(),
        TeamRepoSettings(),
        org="o",
        template="t",
        clock=lambda: NOW,
        pull=pull or NoPullCredentials(),
    )


def repo_row(deploy: datetime | None, pull: datetime | None = None) -> TeamRepository:
    return TeamRepository(deploy_token_expires_at=deploy, pull_secret_expires_at=pull)


def test_deploy_tokens_last_72_hours_but_never_past_the_grace_period() -> None:
    w = worker()
    assert w._deploy_token_seconds(NOW + timedelta(days=30)) == 72 * 3600
    assert w._deploy_token_seconds(NOW + timedelta(hours=10)) == 34 * 3600  # end + 24 h
    assert w._deploy_token_seconds(NOW - timedelta(days=5)) == 3600  # at least an hour


def test_what_is_due_for_renewal() -> None:
    end = NOW + timedelta(days=30)
    w = worker()
    assert w.renewal_due(repo_row(None), end, NOW) == (True, False)  # no pull Secret needed
    assert w.renewal_due(repo_row(NOW + timedelta(hours=30)), end, NOW) == (False, False)
    assert w.renewal_due(repo_row(NOW + timedelta(hours=23)), end, NOW) == (True, False)
    # Already reaching the end of the grace period: not re-issued every check.
    soon = NOW + timedelta(hours=10)
    assert w.renewal_due(repo_row(soon + timedelta(hours=24)), soon, NOW) == (False, False)
    # After the grace period: nothing.
    gone = NOW - timedelta(hours=25)
    assert w.renewal_due(repo_row(NOW + timedelta(minutes=1)), gone, NOW) == (False, False)
    pulled = worker(GitHubAppPullCredentials(InMemoryGitHubClient()))
    far = NOW + timedelta(hours=60)
    assert pulled.renewal_due(repo_row(far, NOW + timedelta(minutes=20)), end, NOW) == (
        False,
        True,
    )
    assert pulled.renewal_due(repo_row(far, NOW + timedelta(minutes=45)), end, NOW) == (
        False,
        False,
    )


def test_the_pull_credential_follows_the_registry() -> None:
    gh = InMemoryGitHubClient()
    assert isinstance(pull_credentials(TeamRepoSettings(), gh), GitHubAppPullCredentials)
    local = TeamRepoSettings(team_repo_image_registry="127.0.0.1:59021/teams")
    assert isinstance(pull_credentials(local, gh), NoPullCredentials)
    forced = TeamRepoSettings(team_repo_pull_credentials="none")
    assert isinstance(pull_credentials(forced, gh), NoPullCredentials)


async def test_the_pull_secret_is_a_docker_config_for_ghcr() -> None:
    gh = InMemoryGitHubClient(org="o")
    await gh.create_repo_from_template("bn1-lumen", template="t")
    credential = await GitHubAppPullCredentials(gh).for_repo("bn1-lumen")
    assert credential is not None
    assert "fake-scoped" not in repr(credential)
    secret = pull_secret("team-x", credential)
    assert (secret["type"], secret["metadata"]["name"]) == (
        "kubernetes.io/dockerconfigjson",
        "ghcr-pull",
    )
    config = json.loads(base64.b64decode(secret["data"][".dockerconfigjson"]))
    entry = config["auths"]["ghcr.io"]
    assert base64.b64decode(entry["auth"]).decode() == f"x-access-token:{credential.password}"


# --- why access was removed (E07.S6) -----------------------------------------------------------


def _member(user_id: uuid.UUID, joined_at: datetime) -> Any:
    from pathcreators.team_repos.queries import MemberAccount

    return MemberAccount(
        user_id=user_id,
        display_name="Maya",
        is_leader=False,
        is_builder=False,
        github_login=None,
        github_user_id=None,
        github_verified=False,
        joined_at=joined_at,
    )


def test_removal_reasons() -> None:
    from pathcreators.team_repos.models import TeamRepoCollaborator
    from pathcreators.team_repos.sync import removal_reason

    maya = uuid.uuid4()
    joined = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    row = TeamRepoCollaborator(
        user_id=maya, github_user_id=7, invited_at=joined + timedelta(hours=1)
    )
    # Still in the membership the account was invited for, with another account (or none).
    assert removal_reason(row, {maya: _member(maya, joined)}, approved=True) == "account_changed"
    # Not on the team.
    assert removal_reason(row, {}, approved=True) == "left_team"
    # Left and joined again before the job ran: a new membership, an empty intake.
    rejoined = _member(maya, joined + timedelta(hours=2))
    assert removal_reason(row, {maya: rejoined}, approved=True) == "left_team"
    # The team is out.
    assert removal_reason(row, {maya: _member(maya, joined)}, approved=False) == (
        "team_not_approved"
    )
