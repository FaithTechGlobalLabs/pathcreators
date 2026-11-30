"""The Creator release workflows and the pipeline steps they run (E14.S4).

The workflow tests read the YAML; the pipeline tests run cli/release/pipeline.sh on a tiny
fake stage (no GoReleaser), with RSA keys generated per test.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REPO_ROOT, load_yaml

WORKFLOWS = REPO_ROOT / ".github" / "workflows"
PIPELINE = REPO_ROOT / "cli" / "release" / "pipeline.sh"
pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")


def workflow(name: str) -> dict:
    return load_yaml(WORKFLOWS / name)


def all_runs(wf: dict) -> str:
    return "\n".join(s.get("run", "") for j in wf["jobs"].values() for s in j["steps"])


# --- release.yml ---------------------------------------------------------------------------


def job_steps(job: str) -> list[dict]:
    return workflow("release.yml")["jobs"][job]["steps"]


def test_release_runs_on_version_tags_only_and_never_publishes_to_github() -> None:
    wf = workflow("release.yml")
    assert wf[True] == {"push": {"tags": ["v*"]}}
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"] == {"group": "release", "cancel-in-progress": False}
    for job in wf["jobs"].values():
        assert "permissions" not in job  # nothing gets write access
    # Only the jobs that use signing secrets enter the protected environment.
    assert "environment" not in wf["jobs"]["build"]
    assert wf["jobs"]["macos"]["environment"] == "release"
    assert wf["jobs"]["publish"]["environment"] == "release"
    text = (WORKFLOWS / "release.yml").read_text()
    for forbidden in (
        "gh release",
        "git push",
        "git tag",
        "git fetch",
        "softprops",
        "goreleaser-action",
    ):
        assert forbidden not in text
    goreleaser = load_yaml(REPO_ROOT / "cli" / ".goreleaser.yaml")
    assert goreleaser["release"] == {"disable": True}


def test_release_is_cut_from_main_and_runs_every_pipeline_step_in_order() -> None:
    wf = workflow("release.yml")
    runs = all_runs(wf)
    # fetch-depth: 0 already fetched origin/main; no credential-less fetch on a private repo.
    checkout = job_steps("build")[0]
    assert checkout["with"]["fetch-depth"] == 0
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" refs/remotes/origin/main' in runs
    order = ["build", "sign-macos", "plan", "sign-windows", "fetch-channel", "plugin", "seal",
             "verify", "upload"]  # fmt: skip
    positions = [runs.index(f"cli/release/pipeline.sh {step}") for step in order]
    assert positions == sorted(positions)
    env = next(s for s in job_steps("build") if s.get("id") == "build")["env"]
    assert env["CREATOR_SIGNING_PUBLIC_KEY"] == "${{ vars.CREATOR_SIGNING_PUBLIC_KEY }}"
    assert env["CREATOR_RELEASE_SNAPSHOT"] == "0"
    assert "CREATOR_RELEASE_SKIP_TESTS" not in env  # GoReleaser runs go test first


def test_release_jobs_share_no_caches() -> None:
    for job in workflow("release.yml")["jobs"].values():
        for step in job["steps"]:
            uses = step.get("uses", "")
            assert "actions/cache" not in uses
            if "setup-go" in uses:
                assert step["with"]["cache"] is False
            if "setup-uv" in uses:
                assert step["with"]["enable-cache"] is False


def test_optional_signing_is_switched_and_gated() -> None:
    jobs = workflow("release.yml")["jobs"]
    assert jobs["macos"]["if"] == "vars.CREATOR_MACOS_SIGNING == 'true'"
    assert jobs["macos"]["runs-on"].startswith("macos")
    # publish still runs when macOS signing was switched off, never when it failed.
    cond = jobs["publish"]["if"]
    assert "needs.macos.result == 'skipped'" in cond
    assert "needs.macos.result == 'success'" in cond


def test_plan_gets_presence_booleans_not_secret_values() -> None:
    plan = next(s for s in job_steps("publish") if s.get("run") == "cli/release/pipeline.sh plan")
    for name, value in plan["env"].items():
        if "secrets." in value:
            assert value == f"${{{{ secrets.{name} != '' }}}}", name


def test_secrets_reach_only_the_steps_that_use_them() -> None:
    publish = workflow("release.yml")["jobs"]["publish"]
    assert not any("secrets." in str(v) for v in publish["env"].values())
    s3_steps = [
        s.get("name", "") for s in publish["steps"] if "AWS_SECRET_ACCESS_KEY" in s.get("env", {})
    ]
    assert len(s3_steps) == 2
    assert s3_steps[0].startswith("Fetch the live plugin channel")
    assert s3_steps[1].startswith("Upload")
    names = [s.get("name", "") for s in publish["steps"]]
    write = next(
        i
        for i, s in enumerate(publish["steps"])
        if "CREATOR_SIGNING_PRIVATE_KEY" in str(s.get("env", {}))
    )
    plugin = names.index("Package and sign the FaithTech plugin")
    seal = next(i for i, n in enumerate(names) if n.startswith("Seal"))
    delete = next(i for i, n in enumerate(names) if n.startswith("Delete the signing key"))
    assert write + 1 == plugin
    assert seal + 1 == delete
    assert 'rm -rf "$RUNNER_TEMP/keys"' in publish["steps"][delete]["run"]
    last = publish["steps"][-1]
    assert last["if"] == "always()"
    assert 'rm -rf "$RUNNER_TEMP/keys"' in last["run"]


# --- compat.yml ----------------------------------------------------------------------------


def test_compat_runs_weekly_and_opens_an_issue_only_on_scheduled_breakage() -> None:
    wf = workflow("compat.yml")
    assert len(wf[True]["schedule"]) == 1
    _minute, _hour, dom, month, dow = wf[True]["schedule"][0]["cron"].split()
    assert (dom, month) == ("*", "*")
    assert dow.isdigit()
    assert "workflow_dispatch" in wf[True]
    assert wf["permissions"] == {"contents": "read"}
    smoke, report = wf["jobs"]["smoke"], wf["jobs"]["report"]
    assert "permissions" not in smoke
    runs = "\n".join(s.get("run", "") for s in smoke["steps"])
    assert "https://claude.ai/install.sh" in runs
    assert "cli/release/compat-smoke.sh" in runs
    install = next(s for s in smoke["steps"] if "claude.ai/install.sh" in s.get("run", ""))
    assert install["shell"] == "bash"  # pipefail, so the retry sees a failed download
    assert report["needs"] == "smoke"
    # Only a Creator/plugin failure opens an issue, not a failed installer download.
    assert report["if"] == (
        "failure() && github.event_name == 'schedule'"
        " && needs.smoke.outputs.compat_failed == 'true'"
    )
    assert smoke["outputs"]["compat_failed"] == "${{ steps.smoke.outputs.compat_failed }}"
    assert report["permissions"] == {"issues": "write"}


# --- pipeline.sh ---------------------------------------------------------------------------


SECRET_PREFIXES = ("APPLE_", "AZURE_", "CREATOR_", "GITHUB_")


def run(
    *args: str, env: dict[str, str] | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(SECRET_PREFIXES)}
    return subprocess.run(
        [str(PIPELINE), *args],
        env={**clean, **(env or {})},
        check=check,
        capture_output=True,
        text=True,
    )


def tool(*cmd: str, cwd: Path | None = None) -> bytes:
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True).stdout


def keypair(folder: Path, name: str = "key", bits: int = 3072) -> Path:
    key = folder / f"{name}.pem"
    tool(
        "openssl",
        "genpkey",
        "-algorithm",
        "RSA",
        "-pkeyopt",
        f"rsa_keygen_bits:{bits}",
        "-out",
        str(key),
    )
    return key


def public_b64(key: Path) -> str:
    return base64.b64encode(
        tool("openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER")
    ).decode()


def public_pem(key: Path, out: Path) -> Path:
    tool("openssl", "pkey", "-in", str(key), "-pubout", "-out", str(out))
    return out


def fake_stage(tmp_path: Path, key: Path) -> Path:
    stage = tmp_path / "stage"
    (stage / "creator").mkdir(parents=True)
    for name in ("creator_linux_amd64", "creator_windows_amd64.exe"):
        (stage / "creator" / name).write_bytes(os.urandom(64))
    (stage / "version").write_text("1.2.3\n")
    public_pem(key, stage / "public-key.pem")
    return stage


def test_plan_skips_unconfigured_steps_with_notices(tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = run("plan", env={"GITHUB_OUTPUT": str(out)})
    assert out.read_text().splitlines() == [
        "macos_signing=false",
        "windows_signing=false",
        "upload=false",
    ]
    assert "NOTICE (macOS signing skipped)" in result.stdout
    assert "NOTICE (Windows signing skipped)" in result.stdout
    assert "NOTICE (Upload skipped)" in result.stdout


def test_half_configured_macos_signing_is_an_error_not_a_skip() -> None:
    result = run("plan", env={"APPLE_TEAM_ID": "TEAM123"}, check=False)
    assert result.returncode != 0
    assert "APPLE_DEVELOPER_ID_CERT_P12" in result.stderr


def test_half_configured_windows_signing_is_a_visible_error(tmp_path: Path) -> None:
    env = {"AZURE_ARTIFACT_SIGNING_TENANT_ID": "tenant", "AZURE_ARTIFACT_SIGNING_ENDPOINT": "e"}
    result = run("plan", env=env, check=False)
    assert result.returncode != 0
    assert "AZURE_ARTIFACT_SIGNING_CLIENT_SECRET" in result.stderr
    # In Actions the error is a workflow command on stdout, not swallowed into a variable.
    result = run(
        "plan",
        env={**env, "GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(tmp_path / "o")},
        check=False,
    )
    assert result.returncode != 0
    assert result.stdout.startswith("::error::signing is half configured")
    # sign-windows itself refuses too.
    stage = tmp_path / "stage"
    stage.mkdir()
    result = run("sign-windows", str(stage), env=env, check=False)
    assert result.returncode != 0
    assert "AZURE_ARTIFACT_SIGNING_CLIENT_ID" in result.stderr


def test_macos_switch_and_secrets_must_agree() -> None:
    result = run("plan", env={"CREATOR_MACOS_SIGNING": "true"}, check=False)
    assert result.returncode != 0
    assert "Apple signing secrets are missing" in result.stderr


def test_build_refuses_a_short_key_and_plain_http_for_a_real_release(tmp_path: Path) -> None:
    short = keypair(tmp_path, "short", bits=2048)
    result = run(
        "build",
        str(tmp_path / "s"),
        env={"CREATOR_SIGNING_PUBLIC_KEY": public_b64(short)},
        check=False,
    )
    assert result.returncode != 0
    assert "2048 bits" in result.stderr

    env = {
        "CREATOR_SIGNING_PUBLIC_KEY": public_b64(keypair(tmp_path)),
        "CREATOR_RELEASE_SNAPSHOT": "0",
        "CREATOR_DEFAULT_SERVER": "http://pathcreators.example.org",
    }
    result = run("build", str(tmp_path / "s"), env=env, check=False)
    assert result.returncode != 0
    assert "https://" in result.stderr


def test_a_real_release_refuses_a_dev_version(tmp_path: Path) -> None:
    """Creator treats "-dev" versions as development builds (config.DevBuild). The go builder
    falls back to 0.0.0-dev when git describe fails; a real release must stop there."""
    env = {
        "CREATOR_SIGNING_PUBLIC_KEY": public_b64(keypair(tmp_path)),
        "CREATOR_RELEASE_SNAPSHOT": "0",
        "CREATOR_RELEASE_BUILDER": "go",
        "CREATOR_DEFAULT_SERVER": "https://pathcreators.example.org",
        "GIT_DIR": str(tmp_path / "no-repository"),  # git describe fails
    }
    result = run("build", str(tmp_path / "s"), env=env, check=False)
    assert result.returncode != 0
    assert "can't be version 0.0.0-dev" in result.stderr
    assert not (tmp_path / "s").exists()  # stopped before building anything


def test_seal_signs_a_version_line_and_refuses_a_key_that_was_not_built_in(tmp_path: Path) -> None:
    key = keypair(tmp_path)
    stage = fake_stage(tmp_path, key)
    other = keypair(tmp_path, "other")
    refused = run("seal", str(stage), env={"CREATOR_SIGNING_KEY": str(other)}, check=False)
    assert refused.returncode != 0
    assert "not the key whose public half was built into creator" in refused.stderr

    run("seal", str(stage), env={"CREATOR_SIGNING_KEY": str(key)})
    sums = (stage / "creator" / "SHA256SUMS").read_text().splitlines()
    assert sums[0] == "version 1.2.3"
    assert [line.split()[1] for line in sums[1:]] == [
        "creator_linux_amd64",
        "creator_windows_amd64.exe",
    ]
    creator = stage / "creator"
    tool("openssl", "dgst", "-sha256", "-verify", str(stage / "public-key.pem"),
         "-signature", str(creator / "SHA256SUMS.sig"), str(creator / "SHA256SUMS"))  # fmt: skip
    assert (creator / "install.sh").is_file()
    assert (creator / "install.ps1").is_file()


def test_plugin_keeps_only_bundles_the_live_channel_signed(tmp_path: Path) -> None:
    key = keypair(tmp_path)
    stage = fake_stage(tmp_path, key)
    # A live channel: a genuine old bundle, signed, plus one slipped in afterwards.
    live = stage / "plugin-current"
    live.mkdir()
    (live / "faithtech-plugin_0.9.0.tar.gz").write_bytes(b"old genuine bundle")
    sums = tool("sha256sum", "faithtech-plugin_0.9.0.tar.gz", cwd=live).decode()
    (live / "SHA256SUMS").write_text("version 0.9.0\n" + sums)
    tool("openssl", "dgst", "-sha256", "-sign", str(key),
         "-out", str(live / "SHA256SUMS.sig"), str(live / "SHA256SUMS"))  # fmt: skip
    (live / "faithtech-plugin_0.9.1.tar.gz").write_bytes(b"slipped in")

    run("plugin", str(stage), env={"CREATOR_SIGNING_KEY": str(key)})
    names = sorted(p.name for p in (stage / "plugin").glob("faithtech-plugin_*.tar.gz"))
    assert "faithtech-plugin_0.9.0.tar.gz" in names
    assert "faithtech-plugin_0.9.1.tar.gz" not in names
    listed = (stage / "plugin" / "SHA256SUMS").read_text()
    assert "faithtech-plugin_0.9.0.tar.gz" in listed
    assert "0.9.1" not in listed


def sealed_stage(tmp_path: Path, key: Path, version: str = "1.2.3") -> Path:
    stage = fake_stage(tmp_path, key)
    (stage / "version").write_text(f"{version}\n")
    (stage / "plugin").mkdir()
    (stage / "plugin" / "faithtech-plugin_1.0.0.tar.gz").write_bytes(b"bundle")
    (stage / "plugin" / "SHA256SUMS").write_text("version 1.0.0\n")
    (stage / "plugin" / "SHA256SUMS.sig").write_bytes(b"sig")
    run("seal", str(stage), env={"CREATOR_SIGNING_KEY": str(key)})
    return stage


def reseal(stage: Path, key: Path, version: str) -> None:
    (stage / "version").write_text(f"{version}\n")
    run("seal", str(stage), env={"CREATOR_SIGNING_KEY": str(key)})


def channel(root: Path) -> str:
    return json.loads((root / "channel.json").read_text())["version"]


def test_upload_to_a_folder_writes_the_version_then_moves_the_pointer(tmp_path: Path) -> None:
    key = keypair(tmp_path)
    stage = sealed_stage(tmp_path, key)
    storage = tmp_path / "storage"
    run("upload", str(stage), f"file://{storage}")
    assert channel(storage) == "1.2.3"
    assert (storage / "1.2.3" / "creator" / "SHA256SUMS").read_text().startswith("version 1.2.3")
    assert (storage / "1.2.3" / "plugin" / "faithtech-plugin_1.0.0.tar.gz").is_file()

    reseal(stage, key, "1.2.4")
    run("upload", str(stage), f"file://{storage}")
    assert channel(storage) == "1.2.4"
    assert (storage / "1.2.3" / "creator").is_dir()  # the previous release stays for a rollback
    # The live version is never overwritten.
    again = run("upload", str(stage), f"file://{storage}", check=False)
    assert again.returncode != 0
    assert "being served" in again.stderr


def test_a_failed_folder_upload_leaves_the_channel_on_the_old_version(tmp_path: Path) -> None:
    key = keypair(tmp_path)
    stage = sealed_stage(tmp_path, key)
    storage = tmp_path / "storage"
    run("upload", str(stage), f"file://{storage}")
    reseal(stage, key, "1.2.4")
    (stage / "plugin" / "faithtech-plugin_1.0.0.tar.gz").chmod(0)  # the copy fails halfway
    failed = run("upload", str(stage), f"file://{storage}", check=False)
    (stage / "plugin" / "faithtech-plugin_1.0.0.tar.gz").chmod(0o644)
    assert failed.returncode != 0
    assert channel(storage) == "1.2.3"
    assert not (storage / "1.2.4").exists()
    # A re-run after the failure completes the release.
    run("upload", str(stage), f"file://{storage}")
    assert channel(storage) == "1.2.4"


FAKE_AWS = r"""#!/usr/bin/env python3
# A stand-in for `aws s3` (cp, sync, ls) over a local folder: s3://b/key -> $FAKE_S3/b/key.
# FAKE_S3_FAIL_ON makes a copy to a key containing it fail, like a dropped connection.
import os, shutil, sys
from pathlib import Path

args = [a for a in sys.argv[1:]]
if args[:1] == ["--endpoint-url"]:
    args = args[2:]
assert args[0] == "s3", args
cmd, rest = args[1], args[2:]
flags = {a for a in rest if a.startswith("--")}
pos, skip = [], False
for a in rest:
    if skip:
        skip = False
        continue
    if a in ("--content-type", "--cache-control", "--exclude"):
        skip = True
        continue
    if not a.startswith("--"):
        pos.append(a)
root = Path(os.environ["FAKE_S3"])
fail = os.environ.get("FAKE_S3_FAIL_ON")

if os.environ.get("FAKE_S3_DENY"):
    sys.exit("fatal error: An error occurred (403) when calling the HeadObject operation: "
             "Forbidden")

def local(p):
    return root / p[len("s3://"):] if p.startswith("s3://") else Path(p)

def put(src, dst):
    if fail and fail in str(dst):
        sys.exit("upload failed: connection reset")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)

if cmd == "cp":
    src, dst = local(pos[0]), local(pos[1])
    if pos[0].startswith("s3://") and not src.is_file():
        sys.exit("fatal error: An error occurred (404) when calling the HeadObject operation: "
                 f"Key \"{pos[0]}\" does not exist")
    put(src, dst)
elif cmd == "sync":
    src, dst = local(pos[0]), local(pos[1])
    files = [p for p in src.rglob("*") if p.is_file()] if src.is_dir() else []
    for f in sorted(files):
        put(f, dst / f.relative_to(src))
    if "--delete" in flags and dst.is_dir():
        for f in [p for p in dst.rglob("*") if p.is_file()]:
            if not (src / f.relative_to(dst)).exists():
                f.unlink()
elif cmd == "ls":
    base = local(pos[0])
    for f in sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else []:
        print(f"2026-11-29 00:00:00 {f.stat().st_size} {f.relative_to(root)}")
"""


def fake_aws(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "aws").write_text(FAKE_AWS)
    (bin_dir / "aws").chmod(0o755)
    (tmp_path / "s3").mkdir()
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_S3": str(tmp_path / "s3")}


def test_only_a_missing_pointer_counts_as_no_channel(tmp_path: Path) -> None:
    key = keypair(tmp_path)
    env = fake_aws(tmp_path)
    bucket = tmp_path / "s3" / "releases" / "creator"
    stage = sealed_stage(tmp_path, key)
    run("upload", str(stage), "s3://releases/creator", env=env)
    # Access denied is not "no channel": neither step goes on as if the storage were empty.
    denied = {**env, "FAKE_S3_DENY": "1"}
    for step in ("fetch-channel", "upload"):
        result = run(step, str(stage), "s3://releases/creator", env=denied, check=False)
        assert result.returncode != 0, step
        assert "(403)" in result.stderr
    assert channel(bucket) == "1.2.3"
    # A corrupt pointer stops too, for S3 and for a folder.
    (bucket / "channel.json").write_text("{}")
    result = run("fetch-channel", str(stage), "s3://releases/creator", env=env, check=False)
    assert result.returncode != 0
    assert "names no valid version" in result.stderr
    storage = tmp_path / "storage"
    storage.mkdir()
    (storage / "channel.json").write_text("not json")
    result = run("upload", str(stage), f"file://{storage}", check=False)
    assert result.returncode != 0
    assert "names no valid version" in result.stderr
    # In Actions the error is visible, not captured into a variable.
    gh = {"GITHUB_ACTIONS": "true"}
    result = run("fetch-channel", str(stage), f"file://{storage}", env=gh, check=False)
    assert "::error::" in result.stdout


def test_s3_upload_moves_the_pointer_last_and_a_failure_leaves_the_old_version(
    tmp_path: Path,
) -> None:
    key = keypair(tmp_path)
    env = fake_aws(tmp_path)
    bucket = tmp_path / "s3" / "releases" / "creator"
    stage = sealed_stage(tmp_path, key)
    run("upload", str(stage), "s3://releases/creator", env=env)
    assert channel(bucket) == "1.2.3"
    assert (bucket / "1.2.3" / "creator" / "SHA256SUMS").is_file()

    # 1.2.4's upload drops out on the plugin channel: the pointer stays on 1.2.3.
    reseal(stage, key, "1.2.4")
    failed = run(
        "upload",
        str(stage),
        "s3://releases/creator",
        env={**env, "FAKE_S3_FAIL_ON": "1.2.4/plugin"},
        check=False,
    )
    assert failed.returncode != 0
    assert channel(bucket) == "1.2.3"
    assert (bucket / "1.2.4" / "creator" / "SHA256SUMS").is_file()  # half uploaded, not served

    # The live plugin channel is read through the pointer.
    run("fetch-channel", str(stage), "s3://releases/creator", env=env)
    assert (stage / "plugin-current" / "faithtech-plugin_1.0.0.tar.gz").is_file()

    run("upload", str(stage), "s3://releases/creator", env=env)
    assert channel(bucket) == "1.2.4"


def test_upload_without_storage_is_a_notice(tmp_path: Path) -> None:
    key = keypair(tmp_path)
    stage = fake_stage(tmp_path, key)
    result = run("upload", str(stage))
    assert "NOTICE (Upload skipped)" in result.stdout
