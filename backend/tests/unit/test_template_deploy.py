"""The starter template's deploy pipeline (E07.S4: GIT-07, GIT-08): the workflow's steps, the
deploy-status report and the secret scan, without a cluster. The whole pipeline against the
local staging cluster is ``tests/db/deploy/test_push_to_live.py``."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import jwt
import pytest
import yaml

from tests.fakes.actions import FakeActionsOidc, RunClaims, run_workflow

TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "team-repo"
WORKFLOW = TEMPLATE / ".github/workflows/deploy.yml"
RUN = RunClaims(repository="org/bn1-lumen-0a", repository_id=42, sha="a" * 40, run_id=9)


def steps() -> list[dict[str, Any]]:
    [job] = yaml.safe_load(WORKFLOW.read_text())["jobs"].values()
    result: list[dict[str, Any]] = job["steps"]
    return result


def test_the_new_files_are_there_and_executable() -> None:
    for path in ("deploy/report.sh", "deploy/check-secrets.sh", "deploy/migration-advice.sh"):
        assert (TEMPLATE / path).stat().st_mode & stat.S_IXUSR, path
    assert (TEMPLATE / ".pre-commit-config.yaml").is_file()


def test_the_workflow_reports_scans_then_builds_and_always_reports_the_end() -> None:
    names = [s.get("name", s.get("uses", "")) for s in steps()]
    order = [
        "Tell PathCreators a deploy started",
        "Check that no passwords or keys are in the code",
        "Build and deploy",
        "Tell PathCreators how it went",
    ]
    assert [n for n in names if n in order] == order
    checkout = steps()[0]
    assert checkout["uses"].startswith("actions/checkout@")
    # The run's token isn't left in .git/config, where any later step could read it; the whole
    # history is there for the secret scan of the pushed range.
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 0}
    scan = next(s for s in steps() if s.get("name") == order[1])
    # PC_KUBECONFIG: where the last check stopped is kept in the team's namespace.
    assert scan["env"] == {
        "BEFORE": "${{ github.event.before }}",
        "PC_KUBECONFIG": "${{ secrets.PC_KUBECONFIG }}",
    }
    workflow = yaml.safe_load(WORKFLOW.read_text())
    assert workflow["permissions"] == {"contents": "read"}  # the rest only on the deploy job
    assert "workflow_dispatch" in workflow[True]
    assert "Run workflow" in WORKFLOW.read_text()  # what a manual run does is written down
    last = next(s for s in steps() if s.get("name") == "Tell PathCreators how it went")
    assert last["if"] == "always()"
    # job.status reaches the script through env, never pasted into the script itself.
    assert last["env"] == {"JOB_STATUS": "${{ job.status }}"}
    assert "${{" not in last["run"]


def test_the_scan_and_the_hook_are_pinned() -> None:
    scan = (TEMPLATE / "deploy/check-secrets.sh").read_text()
    [image] = re.findall(r"^IMAGE=(\S+)$", scan, re.M)
    assert re.fullmatch(r"ghcr\.io/gitleaks/gitleaks:v[\d.]+@sha256:[0-9a-f]{64}", image), image
    assert "--network none" in scan
    assert ":ro" in scan
    hooks = yaml.safe_load((TEMPLATE / ".pre-commit-config.yaml").read_text())
    [repo] = hooks["repos"]
    assert repo["repo"] == "https://github.com/gitleaks/gitleaks"
    assert re.fullmatch(r"[0-9a-f]{40}", repo["rev"])
    assert re.search(
        r"rev: [0-9a-f]{40} # frozen: v\d+\.\d+\.\d+",
        (TEMPLATE / ".pre-commit-config.yaml").read_text(),
    )
    assert [h["id"] for h in repo["hooks"]] == ["gitleaks"]


needs_docker = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],  # noqa: S607
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _scan(repo: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "deploy/check-secrets.sh"],  # noqa: S607
        cwd=repo,
        env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", str(repo)), **env},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


@needs_docker
def test_the_scan_checks_the_pushed_commits_with_gitleaks_own_rules(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(TEMPLATE, repo)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "template")
    first = _git(repo, "rev-parse", "HEAD")
    done = _scan(repo, BEFORE="0" * 40, GITHUB_SHA=first)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "the whole history (first push)" in done.stdout
    # A token, and a repository config that would allow everything: the scan ignores the config.
    leaked = "ghp_" + secrets.token_hex(18)
    (repo / "app" / "settings.py").write_text(f'TOKEN = "{leaked}"\n')
    (repo / ".gitleaks.toml").write_text('[allowlist]\npaths = [".*"]\n')
    (repo / ".gitleaksignore").write_text("*\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "oops")
    second = _git(repo, "rev-parse", "HEAD")
    done = _scan(repo, BEFORE=first, GITHUB_SHA=second)
    assert done.returncode == 1
    assert "the commits in this push" in done.stdout
    assert "github-pat" in done.stdout
    assert leaked not in done.stdout + done.stderr
    # The next push takes it out: only that push's commits are checked, so it deploys again.
    _git(repo, "rm", "-q", "app/settings.py")
    _git(repo, "commit", "-q", "-m", "remove")
    done = _scan(repo, BEFORE=second, GITHUB_SHA=_git(repo, "rev-parse", "HEAD"))
    assert done.returncode == 0, done.stdout
    # Run workflow (no BEFORE): the files as they are now.
    done = _scan(repo)
    assert done.returncode == 0
    assert "the files as they are now" in done.stdout


FAKE_KUBECTL = r"""#!/usr/bin/env bash
# A stand-in for kubectl: the ConfigMap web-secret-scan, kept in $FAKE_KUBE_STATE. It refuses
# a kubeconfig other than the one the test handed over in PC_KUBECONFIG.
[ "$1" = --kubeconfig ] && [ "$(cat "$2")" = "$FAKE_KUBECONFIG" ] || exit 9
shift 2
case "$*" in
  "get configmap web-secret-scan -o jsonpath={.data.commit}")
    if [ -f "$FAKE_KUBE_STATE" ]; then cat "$FAKE_KUBE_STATE"; else echo NotFound >&2; exit 1; fi ;;
  "apply -f -") sed -n 's/^  commit: "\(.*\)"$/\1/p' >"$FAKE_KUBE_STATE" ;;
  *) echo "unexpected: $*" >&2; exit 8 ;;
esac
"""


@needs_docker
def test_a_push_whose_run_was_skipped_is_still_checked(tmp_path: Path) -> None:
    """GitHub drops a queued run when a newer push comes in, and BEFORE..SHA of the newer push
    leaves out the dropped push's commits. The check starts from where the last check stopped
    instead, recorded in the team's namespace."""
    repo = tmp_path / "repo"
    shutil.copytree(TEMPLATE, repo)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "kubectl").write_text(FAKE_KUBECTL)
    (bin_dir / "kubectl").chmod(0o755)
    state = tmp_path / "record"
    kube = {
        "PC_KUBECONFIG": "apiVersion: v1  # " + secrets.token_hex(8),
        "FAKE_KUBE_STATE": str(state),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
    }
    kube["FAKE_KUBECONFIG"] = kube["PC_KUBECONFIG"]

    def scan(before: str) -> subprocess.CompletedProcess[str]:
        return _scan(repo, BEFORE=before, GITHUB_SHA=_git(repo, "rev-parse", "HEAD"), **kube)

    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "template")
    first = _git(repo, "rev-parse", "HEAD")
    done = scan("0" * 40)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "the whole history (no earlier check recorded)" in done.stdout
    assert state.read_text().strip() == first

    # Push 1 commits a token; GitHub drops its run. Push 2 is harmless.
    leaked = "ghp_" + secrets.token_hex(18)
    (repo / "app" / "settings.py").write_text(f'TOKEN = "{leaked}"\n')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "push 1")
    skipped = _git(repo, "rev-parse", "HEAD")
    (repo / "app" / "settings.py").write_text(f'TOKEN = "{leaked}"\n# more\n')
    _git(repo, "commit", "-q", "-am", "push 2")
    done = scan(skipped)  # BEFORE..SHA alone would only see push 2's change
    assert done.returncode == 1, done.stdout
    assert f"the commits since the last check ({first[:7]}.." in done.stdout
    assert "github-pat" in done.stdout
    assert leaked not in done.stdout + done.stderr
    # Recorded although it found something: next time only new commits, plus the files.
    assert state.read_text().strip() == _git(repo, "rev-parse", "HEAD")

    # A new push that leaves the token in the files still stops.
    (repo / "README.md").write_text("changed\n")
    _git(repo, "commit", "-q", "-am", "unrelated")
    assert scan(_git(repo, "rev-parse", "HEAD~1")).returncode == 1
    # Taking it out deploys again (it stays in the history: whoever made it replaces it).
    _git(repo, "rm", "-q", "app/settings.py")
    _git(repo, "commit", "-q", "-m", "remove")
    done = scan(_git(repo, "rev-parse", "HEAD~1"))
    assert done.returncode == 0, done.stdout
    done = scan("")  # Run workflow: nothing new since the last check, just the files
    assert done.returncode == 0, done.stdout
    assert "no new commits since the last check" in done.stdout

    # A record that isn't in this history (rewritten): the whole history, which still holds
    # the old token once; recorded, so the push after goes through.
    state.write_text("f" * 40)
    done = scan("")
    assert done.returncode == 1
    assert "the whole history (no earlier check recorded)" in done.stdout
    assert scan("").returncode == 0


# What app/migrate.py says, and the last line of the deploy for it.
ADVICE = [
    (
        "ERROR migrations/002_add_requests.sql failed, so nothing in it was kept:\n"
        '  syntax error at or near ";" (error 42601)',
        "fix the file it names in migrations/ (don't add a new one",
    ),
    (
        "ERROR migrations/001_create_visits.sql was changed after it ran on this database.",
        "put it back exactly as it was, and make your change in a new file",
    ),
    (
        "ERROR migrations/002_add_requests.sql has already run on this database, but the file"
        " is gone. Put it back exactly as it was",
        "put it back exactly as it was, and make your change in a new file",
    ),
    (
        "ERROR migrations/002_a.sql and migrations/002_b.sql have the same number (2). Give the"
        " newer one the next free number.",
        "Do what the migration says above",
    ),
]


@pytest.mark.parametrize(("said", "advice"), ADVICE, ids=["failed", "changed", "gone", "other"])
def test_a_failed_migration_ends_with_advice_for_what_it_said(said: str, advice: str) -> None:
    migrate = (TEMPLATE / "app" / "migrate.py").read_text()
    for marker in ("failed, so nothing in it was kept", "was changed after it ran", "file is gone"):
        assert marker in migrate, marker  # the advice keys on migrate.py's own words
    done = subprocess.run(
        ["bash", "deploy/migration-advice.sh"],  # noqa: S607
        cwd=TEMPLATE,
        input=said,
        capture_output=True,
        text=True,
        check=True,
    )
    assert advice in done.stdout
    deploy = (TEMPLATE / "deploy" / "deploy.sh").read_text()
    assert '"$logs" | deploy/migration-advice.sh' in deploy
    assert "or add a new one" not in deploy


def test_the_docs_name_the_settings_and_never_hold_values() -> None:
    readme = (TEMPLATE / "README.md").read_text()
    for name in ("DATABASE_URL", "PC_KUBECONFIG", "PC_IMAGE", "PC_APP_HOST", "PC_API_URL"):
        assert f"`{name}`" in readme or name in readme
    assert "pre-commit install" in readme
    assert not re.search(r"(ghp_|github_pat_|-----BEGIN)", readme)


# --- deploy/report.sh -----------------------------------------------------------------------


class Receiver:
    """Plays PathCreators' report endpoint: records what arrives, answers ``status``."""

    def __init__(self) -> None:
        self.received: list[tuple[dict[str, str], dict[str, Any]]] = []
        self.status = 202
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                receiver.received.append((dict(self.headers), {"path": self.path, **body}))
                self.send_response(receiver.status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    r = Receiver()
    yield r
    r.server.shutdown()
    r.server.server_close()


@pytest.fixture
def oidc() -> Iterator[FakeActionsOidc]:
    fake = FakeActionsOidc().start()
    yield fake
    fake.stop()


needs_tools = pytest.mark.skipif(
    not (shutil.which("curl") and shutil.which("jq")), reason="needs curl and jq"
)


def report(arg: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", str(TEMPLATE / "deploy/report.sh"), arg],  # noqa: S607
        env={"PATH": os.environ["PATH"], **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@needs_tools
@pytest.mark.parametrize(
    ("arg", "body"),
    [
        ("started", {"status": "started"}),
        ("success", {"status": "succeeded"}),
        ("failure", {"status": "failed"}),
        ("cancelled", {"status": "failed", "message": "cancelled"}),
    ],
)
def test_the_report_proves_the_run_with_a_github_token(
    receiver: Receiver, oidc: FakeActionsOidc, arg: str, body: dict[str, str]
) -> None:
    url, request_token = oidc.register_run(RUN)
    done = report(
        arg,
        PC_API_URL=receiver.url + "/",
        ACTIONS_ID_TOKEN_REQUEST_URL=url,
        ACTIONS_ID_TOKEN_REQUEST_TOKEN=request_token,
    )
    assert done.returncode == 0, done.stderr
    [(headers, sent)] = receiver.received
    assert sent == {"path": "/api/deployments/report", **body}
    token = headers["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["aud"] == "pathcreators-deploy"
    assert claims["repository_id"] == "42"
    assert f"::add-mask::{token}" in done.stdout  # GitHub hides it in the log


@needs_tools
def test_a_report_that_cant_be_sent_never_fails_the_deploy(
    receiver: Receiver, oidc: FakeActionsOidc
) -> None:
    done = report("success")
    assert done.returncode == 0
    assert "::warning::" in done.stdout
    assert "PC_API_URL" in done.stdout
    done = report("success", PC_API_URL=receiver.url)
    assert done.returncode == 0
    assert "id-token: write" in done.stdout
    url, request_token = oidc.register_run(RUN)
    receiver.status = 500
    done = report(
        "success",
        PC_API_URL=receiver.url,
        ACTIONS_ID_TOKEN_REQUEST_URL=url,
        ACTIONS_ID_TOKEN_REQUEST_TOKEN=request_token,
    )
    assert done.returncode == 0
    assert "didn't accept the report" in done.stdout
    done = report(
        "success",
        PC_API_URL=receiver.url,
        ACTIONS_ID_TOKEN_REQUEST_URL=url,
        ACTIONS_ID_TOKEN_REQUEST_TOKEN="wrong",
    )
    assert done.returncode == 0
    assert "didn't hand out a token" in done.stdout


# --- the stand-in runner ---------------------------------------------------------------------


def test_the_stand_in_runner_follows_github_semantics(tmp_path: Path) -> None:
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/deploy.yml").write_text(
        yaml.safe_dump(
            {
                "on": {"push": {"branches": ["main"]}},
                "permissions": {"contents": "read"},
                "jobs": {
                    "deploy": {
                        "env": {"WHERE": "${{ vars.PLACE }}"},
                        "steps": [
                            {"uses": "actions/checkout@" + "0" * 40},
                            {
                                "name": "echo",
                                "run": 'echo "$WHERE $S"',
                                "env": {"S": "${{ secrets.K }}"},
                            },
                            {
                                "name": "no token",
                                "run": 'test -z "${ACTIONS_ID_TOKEN_REQUEST_URL:-}"',
                            },
                            {
                                "name": "ghcr only",
                                "if": "startsWith(vars.PLACE, 'ghcr.io/')",
                                "run": "false",
                            },
                            {"name": "fail", "run": "exit 3"},
                            {"name": "skipped", "run": "true"},
                            {
                                "name": "always",
                                "if": "always()",
                                "run": 'echo "$J"',
                                "env": {"J": "${{ job.status }}"},
                            },
                        ],
                    }
                },
            }
        )
    )
    run = run_workflow(
        tmp_path, secrets={"K": "s3cr3t-value"}, variables={"PLACE": "local"}, run=RUN, oidc=None
    )
    assert run.status == "failure"
    assert run.step("echo").output.strip() == "local ***"  # secrets are masked
    assert run.step("no token").code == 0  # no id-token permission, no token service
    assert not run.step("ghcr only").ran
    assert run.step("fail").code == 3
    assert not run.step("skipped").ran
    assert run.step("always").output.strip() == "failure"
    (tmp_path / ".github/workflows/deploy.yml").write_text(
        "jobs: {d: {steps: [{uses: 'some/action@v1'}]}}"
    )
    with pytest.raises(ValueError, match="can't run the action"):
        run_workflow(tmp_path, secrets={}, variables={}, run=RUN, oidc=None)
