"""The cluster scripts can only ever act on pc-e02s3, whatever the calling shell inherited."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ENV_SH = Path(__file__).resolve().parent.parent / "cluster" / "env.sh"

KUBECONFIG = """apiVersion: v1
kind: Config
clusters: [{{name: c, cluster: {{server: "https://127.0.0.1:{port}"}}}}]
users: [{{name: u, user: {{token: x}}}}]
contexts: [{{name: {ctx}, context: {{cluster: c, user: u}}}}]
current-context: {ctx}
"""


def run(script: str, **env: str) -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items() if not k.startswith(("PC_", "KUBECONFIG"))}
    return subprocess.run(
        ["bash", "-c", f'. "{ENV_SH}"; {script}'],
        env={**full, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_inherited_staging_settings_are_ignored() -> None:
    out = run(
        'echo "$PC_STAGING_CLUSTER $PC_STAGING_API_PORT $KUBECONFIG"',
        PC_STAGING_CLUSTER="pc-e01s2",
        PC_STAGING_API_PORT="59020",
        PC_STAGING_KUBECONFIG="/tmp/other.kubeconfig",
        KUBECONFIG="/tmp/other.kubeconfig",
    )
    cluster, port, kubeconfig = out.stdout.split()
    assert cluster == "pc-e02s3"
    assert port == "59080"
    assert kubeconfig.endswith("/.run/k3d-pc-e02s3.kubeconfig")


def test_another_cluster_name_is_refused() -> None:
    out = run("echo reached", PC_E02S3_CLUSTER="pc-e01s2")
    assert out.returncode == 3
    assert "reached" not in out.stdout


def test_guard_refuses_a_kubeconfig_for_another_cluster(tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.write_text(KUBECONFIG.format(port=59020, ctx="k3d-pc-e01s2"))
    out = run(f'KUBECONFIG="{other}" guard_cluster; echo reached')
    assert out.returncode == 3
    assert "refusing" in out.stderr
    mine = tmp_path / "mine"
    mine.write_text(KUBECONFIG.format(port=59080, ctx="k3d-pc-e02s3"))
    assert run(f'KUBECONFIG="{mine}" guard_cluster; echo reached').stdout.strip() == "reached"
