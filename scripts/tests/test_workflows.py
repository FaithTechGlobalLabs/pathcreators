"""CI parity (`just ci` == the CI workflow) and the CD secret list (E01.S2.T1/T6)."""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from conftest import REPO_ROOT, load_yaml

WORKFLOWS = REPO_ROOT / ".github" / "workflows"


def just_dependencies(recipe: str) -> list[str]:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    dump = subprocess.run(
        ["just", "--dump", "--dump-format", "json"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    import json

    recipes = json.loads(dump)["recipes"]
    return [d["recipe"] for d in recipes[recipe]["dependencies"]]


def workflow(name: str) -> dict:
    return load_yaml(WORKFLOWS / name)


def run_lines(job: dict) -> list[str]:
    return [step["run"].strip() for step in job["steps"] if "run" in step]


def test_every_ci_recipe_is_a_ci_job_and_nothing_else_runs() -> None:
    """A green `just ci` locally means a green CI: same recipes, no extra steps."""
    jobs = workflow("ci.yml")["jobs"]
    run_in_ci = []
    for job in jobs.values():
        for line in run_lines(job):
            if line.startswith("just "):
                run_in_ci.append(line.removeprefix("just ").strip())
            else:
                # Only tool installation may run outside a just recipe.
                assert line.startswith("scripts/ci/install-tools.sh "), line
    # Browser download for the e2e tests is set-up, not a check.
    run_in_ci = [r for r in run_in_ci if not r.startswith("frontend::setup-e2e")]
    assert sorted(run_in_ci) == sorted(just_dependencies("ci"))


def test_ci_runs_on_pull_requests_and_once_per_push_to_main() -> None:
    on = workflow("ci.yml")[True]  # PyYAML reads the `on:` key as True
    assert "pull_request" in on
    assert "workflow_call" in on
    # Pushes to main run CI through cd.yml only, so each push is checked once.
    assert "push" not in on
    cd = workflow("cd.yml")
    assert cd["jobs"]["ci"]["uses"] == "./.github/workflows/ci.yml"
    assert cd["jobs"]["ci"]["if"] == "github.ref == 'refs/heads/main'"


def test_actions_are_pinned_to_commit_shas() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        for ref in re.findall(r"uses:\s*([^\s#]+)", path.read_text()):
            if ref.startswith("./"):
                continue
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), f"{path.name}: {ref}"


def test_cd_builds_on_main_and_promotes_the_staged_digests_to_production() -> None:
    cd = workflow("cd.yml")
    assert cd[True]["push"] == {"branches": ["main"], "tags": ["v*"]}
    jobs = cd["jobs"]
    assert jobs["images"]["needs"] == "ci"
    assert jobs["images"]["if"] == "github.ref == 'refs/heads/main'"
    assert jobs["staging"]["if"] == "github.ref == 'refs/heads/main'"
    assert jobs["staging"]["with"] == {"environment": "staging"}
    # Production never builds: no dependency on the images job.
    assert jobs["production"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    assert "needs" not in jobs["production"]
    assert jobs["production"]["with"] == {"environment": "production"}

    steps = workflow("deploy.yml")["jobs"]["deploy"]["steps"]
    runs = "\n".join(step.get("run", "") for step in steps)
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in runs
    assert 'source_tag="staged-$GITHUB_SHA"' in runs
    assert "scripts/image-digests.sh" in runs
    assert "--backend-digest" in runs
    assert "--web-digest" in runs
    assert "scripts/promote-images.sh" in runs
    assert "scripts/smoke-test.sh" in runs
    assert "--strict" in runs
    names = [step.get("name", "") for step in steps]
    assert names.index("Smoke test") < names.index("Promote the deployed digests")


def test_cd_syncs_exactly_the_app_secrets_in_the_manifest() -> None:
    manifest = load_yaml(REPO_ROOT / "config" / "secrets.manifest.yaml")["secrets"]
    # Terraform writes the database and Redis URLs (Secret pathcreators-infra), not CD.
    wanted = {e["name"] for e in manifest if "staging" in e["environments"]} - {
        "database_url",
        "database_migrations_url",
        "redis_url",
    }
    step = next(
        s
        for s in workflow("deploy.yml")["jobs"]["deploy"]["steps"]
        if s.get("name", "").startswith("Sync app secrets")
    )
    mapped = {k for k in step["env"] if k != "ENVIRONMENT"}
    assert mapped == wanted
    for name in wanted:
        assert step["env"][name] == f"${{{{ secrets.PC_{name.upper()} }}}}"
        assert re.search(rf"\b{name}\b", step["run"]), f"{name} is not written to a file"


def test_creator_tests_run_on_linux_and_macos() -> None:
    """E14.S6 R-56: most builders bring a Mac, so `just ci-cli` runs there as well."""
    job = workflow("ci.yml")["jobs"]["cli"]
    assert job["runs-on"] == "${{ matrix.os }}"
    assert job["strategy"]["fail-fast"] is False
    systems = job["strategy"]["matrix"]["os"]
    assert any(os.startswith("ubuntu-") for os in systems)
    assert any(os.startswith("macos-") for os in systems)
    assert run_lines(job) == ["just ci-cli"]
