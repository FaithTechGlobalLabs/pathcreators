"""Two team namespaces on the shared local staging cluster (k3d ``pc-e01s2``) for E10.S2.

Only with ``PATHCREATORS_TEST_KUBECONFIG`` (the cluster's admin kubeconfig)::

    PATHCREATORS_TEST_KUBECONFIG=<main checkout>/.run/k3d-pc-e01s2.kubeconfig \\
        just backend::test tests/team_context

What it makes, all named ``pc-e10s2-…`` and deleted afterwards, even on failure:

* ``pc-e10s2-system`` with the ServiceAccount ``pc-e10s2-orchestrator``, standing in for the
  orchestrator: in each team namespace it is bound to the platform's own
  ``pathcreators-team-admin`` ClusterRole, as the namespace reconciler binds the real one;
* ``pc-e10s2-lumen`` and ``pc-e10s2-ember``, each with the ``deploy`` ServiceAccount bound to
  the platform's ``pathcreators-team-deploy`` ClusterRole (the ADR-005 template), a
  ``team-db`` Secret with a generated password, and the team's app:

  - Lumen's app is **broken**: the template's ``app/main.py`` with a syntax error. It prints
    its database URL (as careless apps do), then crashes; Kubernetes restarts it (a crash
    loop);
  - Ember's app runs and prints that it is serving.

The pods use the ``python`` image already on the server node (pinned by digest, pulled
``IfNotPresent``): nothing is downloaded. The admin kubeconfig only sets up, checks and
cleans up; the code under test runs as the stand-in orchestrator, with a short-lived token.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import yaml

KUBECONFIG = os.environ.get("PATHCREATORS_TEST_KUBECONFIG")
API_PORT = os.environ.get("PC_STAGING_API_PORT", "59020")
PREFIX = "pc-e10s2-"
SYSTEM_NS = f"{PREFIX}system"
ORCHESTRATOR = f"{PREFIX}orchestrator"
TEAMS = {"lumen": f"{PREFIX}lumen", "ember": f"{PREFIX}ember"}
NODE = os.environ.get("PC_E10S2_NODE", "k3d-pc-e01s2-server-0")
IMAGE = (
    "docker.io/library/python@sha256:"
    "5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
)
TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "team-repo"


def kubectl(
    *args: str, stdin: str | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("kubectl")
    assert exe, "kubectl is required for the k8s tests"
    result = subprocess.run(  # noqa: S603 - fixed program, test-made arguments
        [exe, *args],
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, "KUBECONFIG": str(KUBECONFIG)},
        timeout=180,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"kubectl {' '.join(args[:3])} failed: {result.stderr.strip()[:400]}")
    return result


def broken_main() -> str:
    """The template's app with the mistake a builder makes: a missing closing bracket."""
    source = (TEMPLATE / "app" / "main.py").read_text()
    lines = source.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("def ") and line.rstrip().endswith(":"):
            lines[i] = line.rstrip()[:-1].replace(")", "", 1) + ":"
            break
    return "\n".join(lines)


def _app_pod(namespace: str, name: str, script: str) -> dict[str, object]:
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace, "labels": {"app": "web"}},
        "spec": {
            "nodeName": NODE,
            "automountServiceAccountToken": False,
            "restartPolicy": "Always",
            "containers": [
                {
                    "name": "web",
                    "image": IMAGE,
                    "imagePullPolicy": "IfNotPresent",
                    "command": ["python", "-u", "-c", script],
                    "envFrom": [{"secretRef": {"name": "team-db"}}],
                    "resources": {"limits": {"cpu": "100m", "memory": "64Mi"}},
                }
            ],
        },
    }


@dataclass
class Cluster:
    orchestrator_kubeconfig: Path
    passwords: dict[str, str]
    broken_source: str

    def restarts(self, team: str) -> int:
        out = kubectl(
            "get", "pods", "-n", TEAMS[team], "-o",
            "jsonpath={.items[0].status.containerStatuses[0].restartCount}", check=False,
        ).stdout  # fmt: skip
        return int(out or 0)


def _objects(team: str, namespace: str, password: str, broken: str) -> list[dict[str, object]]:
    url = f"postgresql://t_{team}:{password}@teams-db:5432/t_{team}"
    secret: dict[str, object] = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "team-db", "namespace": namespace},
        "data": {
            "PGPASSWORD": base64.b64encode(password.encode()).decode(),
            "database_url": base64.b64encode(url.encode()).decode(),
        },
    }
    bindings: list[dict[str, object]] = [
        {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "RoleBinding",
            "metadata": {"name": name, "namespace": namespace},
            "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": sa_ns}],
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": role,
            },
        }
        for name, sa, sa_ns, role in (
            ("deploy", "deploy", namespace, "pathcreators-team-deploy"),
            ("pathcreators-orchestrator", ORCHESTRATOR, SYSTEM_NS, "pathcreators-team-admin"),
        )
    ]
    if team == "lumen":
        script = (
            "import os, sys\n"
            "print('Starting the app with', os.environ['database_url'], flush=True)\n"
            f"source = {broken!r}\n"
            "compile(source, '/srv/app/main.py', 'exec')\n"
        )
    else:
        script = "import time\nprint('ember is serving on 8080', flush=True)\ntime.sleep(3600)\n"
    return [
        {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {"name": "deploy", "namespace": namespace},
            "automountServiceAccountToken": False,
        },
        secret,
        *bindings,
        _app_pod(namespace, "web", script),
    ]


def _guard() -> None:
    server = kubectl(
        "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"
    ).stdout
    if not server.endswith(f":{API_PORT}"):
        raise AssertionError(f"refusing: the kubeconfig points at {server}, not :{API_PORT}")


def _cleanup() -> None:
    for ns in (SYSTEM_NS, *TEAMS.values()):
        kubectl("delete", "namespace", ns, "--ignore-not-found", "--wait=false", check=False)


def _orchestrator_kubeconfig(tmp: Path) -> Path:
    token = kubectl("create", "token", ORCHESTRATOR, "-n", SYSTEM_NS, "--duration=20m").stdout
    admin = yaml.safe_load(Path(str(KUBECONFIG)).read_text())
    context = next(c for c in admin["contexts"] if c["name"] == admin["current-context"])
    cluster = next(c for c in admin["clusters"] if c["name"] == context["context"]["cluster"])
    doc = {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{"name": "c", "cluster": cluster["cluster"]}],
        "users": [{"name": "orchestrator", "user": {"token": token.strip()}}],
        "contexts": [{"name": "o", "context": {"cluster": "c", "user": "orchestrator"}}],
        "current-context": "o",
    }
    path = tmp / "orchestrator.kubeconfig"
    path.write_text(yaml.safe_dump(doc))
    path.chmod(0o600)
    return path


@contextmanager
def team_namespaces(tmp: Path) -> Iterator[Cluster]:
    _guard()
    _cleanup()
    for _ in range(60):  # a previous run's namespaces may still be terminating
        listed = kubectl("get", "namespaces", "-o", "name").stdout
        if not any(f"namespace/{ns}" in listed for ns in (SYSTEM_NS, *TEAMS.values())):
            break
        time.sleep(2)
    passwords = {team: secrets.token_urlsafe(18) + "/x@" for team in TEAMS}
    broken = broken_main()
    try:
        for ns in (SYSTEM_NS, *TEAMS.values()):
            kubectl("create", "namespace", ns)
        kubectl("create", "serviceaccount", ORCHESTRATOR, "-n", SYSTEM_NS)
        for team, ns in TEAMS.items():
            docs = _objects(team, ns, passwords[team], broken)
            kubectl(
                "apply",
                "-f",
                "-",
                stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": docs}),
            )
        cluster = Cluster(_orchestrator_kubeconfig(tmp), passwords, broken)
        deadline = time.time() + 120
        while cluster.restarts("lumen") < 1:
            if time.time() > deadline:
                described = kubectl("describe", "pods", "-n", TEAMS["lumen"], check=False).stdout
                raise AssertionError(
                    f"Lumen's app never crashed and restarted:\n{described[-1500:]}"
                )
            time.sleep(2)
        yield cluster
    finally:
        _cleanup()
