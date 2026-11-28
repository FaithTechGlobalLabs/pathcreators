"""scripts/git-hooks/post-receive-local-staging: background, locked, logged, latest-wins."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import REPO_ROOT

HOOK = REPO_ROOT / "scripts" / "git-hooks" / "post-receive-local-staging"

# Stand-in for scripts/deploy-local-staging.sh inside the pushed commit: records each run,
# flags overlapping runs, and takes a while so the push would notice if it waited.
FAKE_DEPLOY = """#!/usr/bin/env bash
set -euo pipefail
out=${PC_TEST_OUT:?}
if ! mkdir "$out/running" 2>/dev/null; then echo overlap >>"$out/overlaps"; fi
echo "$*" >>"$out/deploys"
sleep "${PC_TEST_SLEEP:-1}"
rmdir "$out/running"
"""


def git(*args: str, cwd: Path, env: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env
    ).stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> dict[str, Path]:
    bare = tmp_path / "remote.git"
    dev = tmp_path / "dev"
    out = tmp_path / "out"
    out.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    (bare / "hooks" / "post-receive").symlink_to(HOOK)
    (bare / "pc-local-staging.env").write_text(f"PC_TEST_OUT={out}\nPC_TEST_SLEEP=2\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(dev)], check=True)
    for key, value in (
        ("user.name", "Test"),
        ("user.email", "test@example.invalid"),
        ("core.hooksPath", "/dev/null"),
        ("commit.gpgsign", "false"),
    ):
        git("config", key, value, cwd=dev)
    script = dev / "scripts" / "deploy-local-staging.sh"
    script.parent.mkdir(parents=True)
    script.write_text(FAKE_DEPLOY)
    script.chmod(0o755)
    git("add", ".", cwd=dev)
    git("commit", "-qm", "init", cwd=dev)
    git("remote", "add", "origin", str(bare), cwd=dev)
    return {"bare": bare, "dev": dev, "out": out}


def commit_and_push(dev: Path, msg: str, ref: str = "main") -> float:
    (dev / "copy.txt").write_text(msg)
    git("add", ".", cwd=dev)
    git("commit", "-qm", msg, cwd=dev)
    started = time.monotonic()
    git("push", "-q", "origin", f"HEAD:{ref}", cwd=dev)
    return time.monotonic() - started


def wait_for(predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.2)
    raise AssertionError("timed out")


def last_deployed(bare: Path) -> str:
    path = bare / "pc-deploy.last"
    return path.read_text().strip() if path.exists() else ""


def test_push_to_main_returns_at_once_and_deploys_in_the_background(
    remote: dict[str, Path],
) -> None:
    took = commit_and_push(remote["dev"], "one")
    assert took < 2, f"the push waited {took:.1f}s for the deploy"
    head = git("rev-parse", "HEAD", cwd=remote["dev"])
    wait_for(lambda: last_deployed(remote["bare"]) == head)
    deploys = (remote["out"] / "deploys").read_text().splitlines()
    assert deploys == [f"--tag {head[:12]} --no-browser"]
    log = (remote["bare"] / "pc-deploy.log").read_text()
    assert "queueing a deploy" in log
    assert f"{head} is live" in log


def test_other_branches_do_not_deploy(remote: dict[str, Path]) -> None:
    commit_and_push(remote["dev"], "feature", ref="feature")
    time.sleep(1.5)
    assert not (remote["out"] / "deploys").exists()
    assert not (remote["bare"] / "pc-deploy.log").exists()


def test_a_burst_of_pushes_never_overlaps_and_ends_on_the_newest_commit(
    remote: dict[str, Path],
) -> None:
    for i in range(3):
        commit_and_push(remote["dev"], f"burst {i}")
    head = git("rev-parse", "HEAD", cwd=remote["dev"])
    wait_for(lambda: last_deployed(remote["bare"]) == head, timeout=60)
    # Let any queued job finish: they find the newest commit live and skip.
    log = remote["bare"] / "pc-deploy.log"

    def finished_jobs() -> int:
        text = log.read_text() if log.exists() else ""
        return sum(text.count(m) for m in (" is live (", "already live; skipping", "FAILED"))

    # Every push queues one job, and every job ends with exactly one outcome line.
    wait_for(lambda: finished_jobs() == 3, timeout=60)
    text = log.read_text()
    assert text.count("queueing a deploy") == 3
    assert not (remote["out"] / "overlaps").exists()
    deploys = (remote["out"] / "deploys").read_text().splitlines()
    assert deploys[-1] == f"--tag {head[:12]} --no-browser"
    # Jobs that find the newest commit already live skip instead of redeploying it.
    assert len(deploys) + text.count("already live; skipping") == 3
    assert "FAILED" not in text


def test_a_failed_deploy_is_logged_and_not_marked_live(remote: dict[str, Path]) -> None:
    script = remote["dev"] / "scripts" / "deploy-local-staging.sh"
    script.write_text("#!/usr/bin/env bash\nexit 3\n")
    commit_and_push(remote["dev"], "broken")
    wait_for(lambda: "FAILED" in (remote["bare"] / "pc-deploy.log").read_text())
    assert last_deployed(remote["bare"]) == ""
