"""scripts/k8s_secrets.py: .secrets/ files -> the pathcreators-app Secret, names only on stderr."""

from __future__ import annotations

import base64
import json
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO_ROOT, load_yaml

SCRIPT = REPO_ROOT / "scripts" / "k8s_secrets.py"
MANIFEST = REPO_ROOT / "config" / "secrets.manifest.yaml"


def run(source: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--env",
            "staging",
            "--from",
            str(source),
            "--namespace",
            "ns",
            *extra,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def staging_names() -> set[str]:
    entries = load_yaml(MANIFEST)["secrets"]
    return {e["name"] for e in entries if "staging" in e["environments"]}


def test_builds_one_key_per_file_and_skips_infra_owned_names(tmp_path: Path) -> None:
    value = secrets.token_urlsafe(24)
    (tmp_path / "session_secret").write_text(value)
    (tmp_path / "database_url").write_text(
        "postgresql+asyncpg://u:" + secrets.token_hex(8) + "@h/d"
    )
    (tmp_path / "anthropic_api_key").write_text(secrets.token_hex(8))  # local only

    result = run(tmp_path)

    assert result.returncode == 0, result.stderr
    secret = json.loads(result.stdout)
    assert secret["kind"] == "Secret"
    assert secret["metadata"] == {
        "name": "pathcreators-app",
        "namespace": "ns",
        "labels": {
            "app.kubernetes.io/part-of": "pathcreators",
            "app.kubernetes.io/managed-by": "k8s-secrets",
        },
    }
    assert set(secret["data"]) == {"session_secret"}
    assert base64.b64decode(secret["data"]["session_secret"]).decode() == value
    # database_url / redis_url come from Terraform (pathcreators-infra); never from here.
    assert "database_url" not in result.stdout


def test_stderr_names_secrets_but_never_shows_values(tmp_path: Path) -> None:
    value = secrets.token_urlsafe(24)
    (tmp_path / "session_secret").write_text(value)
    result = run(tmp_path)
    assert "session_secret" in result.stderr
    assert value not in result.stderr
    assert base64.b64encode(value.encode()).decode() not in result.stderr


def test_missing_secrets_are_listed_and_fail_only_with_strict(tmp_path: Path) -> None:
    (tmp_path / "session_secret").write_text(secrets.token_urlsafe(8))
    (tmp_path / "smtp_password").write_text("  \n")  # empty counts as missing
    lenient = run(tmp_path)
    assert lenient.returncode == 0
    assert "smtp_password" in lenient.stderr.split("not set (skipped):")[1]
    assert run(tmp_path, "--strict").returncode == 1


def test_wanted_names_follow_the_manifest() -> None:
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import k8s_secrets
    finally:
        sys.path.pop(0)
    wanted = set(k8s_secrets.wanted_names(MANIFEST, "staging"))
    assert wanted == staging_names() - {"database_url", "database_migrations_url", "redis_url"}


@pytest.mark.parametrize("env", ["local", "dev", ""])
def test_rejects_unknown_environments(tmp_path: Path, env: str) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--env", env, "--from", str(tmp_path), "--namespace", "ns"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
