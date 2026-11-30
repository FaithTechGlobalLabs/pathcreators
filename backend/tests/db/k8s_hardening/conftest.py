"""Security hardening checks on the shared local staging cluster (k3d ``pc-e01s2``): F-03, F-06
and F-09 of the threat model, against the real API server's admission and token checks.

Runs only with ``PATHCREATORS_TEST_KUBECONFIG`` pointing at that cluster's kubeconfig::

    k3d kubeconfig get pc-e01s2 > .run/pc-e01s2.kubeconfig
    PATHCREATORS_TEST_KUBECONFIG=$PWD/.run/pc-e01s2.kubeconfig \\
        just backend::test tests/db/k8s_hardening

Everything this creates is named ``pc-sec2-…`` and removed afterwards, even on failure:

* namespaces ``pc-sec2-system`` (the orchestrator's ServiceAccount) and ``pc-sec2-team-a`` (a
  team namespace built by the orchestrator), labelled ``pathcreators.io/test-run=pc-sec2``;
* the pods, services and orchestrator-scope admission policies and the orchestrator's
  ClusterRoles and ClusterRoleBinding under test names. The team policies select only
  namespaces with the run label, and the scope policy matches only the test's ServiceAccount,
  so nothing else on the shared cluster is affected. (The listeners policy and Role live in the
  shared Gateway's namespace and aren't needed here.)

The orchestrator runs as its own ServiceAccount with a short-lived token, never as
cluster-admin; probes of what cluster-admin may do use the admin kubeconfig.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from pathcreators.integrations.kubernetes import KubernetesApi
from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.integrations.kubernetes.team_namespace import (
    TeamNamespaceSettings,
    admin_binding,
    deploy_kubeconfig,
    policy_names,
    render_cluster_policies,
    render_cluster_rbac,
    render_team_namespace,
)
from tests.db.k8s.conftest import API_PORT, KUBECONFIG, guard, kubectl

PREFIX = "pc-sec2-"
RUN_LABEL_KEY = "pathcreators.io/test-run"
RUN_LABEL = "pc-sec2"
SYSTEM_NS = f"{PREFIX}system"
TEAM_NS = f"{PREFIX}team-a"
ORCHESTRATOR_SA = f"{PREFIX}orchestrator"
TEAM_ID = uuid.UUID("00000000-0000-4000-8000-000000005ec2")
EVENT_ID = uuid.UUID("00000000-0000-4000-8000-0000000e5ec2")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/tests/db/k8s_hardening/" in str(item.path):
            item.add_marker(pytest.mark.k8s)
            if not KUBECONFIG:
                item.add_marker(pytest.mark.skip(reason="PATHCREATORS_TEST_KUBECONFIG is not set"))


def settings() -> TeamNamespaceSettings:
    return TeamNamespaceSettings(
        team_namespace_extra_labels={RUN_LABEL_KEY: RUN_LABEL},
        team_namespace_policy_prefix=f"{PREFIX}team-",
        team_namespace_policy_selector={"pathcreators.io/kind": "team", RUN_LABEL_KEY: RUN_LABEL},
        team_namespace_rbac_prefix=PREFIX,
        team_namespace_orchestrator_service_account=ORCHESTRATOR_SA,
        team_namespace_orchestrator_namespace=SYSTEM_NS,
    )


def cleanup(*, wait: bool = True) -> None:
    kubectl(
        "delete",
        "namespace",
        "-l",
        f"{RUN_LABEL_KEY}={RUN_LABEL}",
        f"--wait={str(wait).lower()}",
        "--timeout=180s",
        check=False,
        timeout=200,
    )
    names = policy_names(settings())
    for kind in ("validatingadmissionpolicybinding", "validatingadmissionpolicy"):
        for name in (names.pods, names.services, names.scope):
            kubectl("delete", kind, name, "--ignore-not-found", check=False)
    kubectl(
        "delete", "clusterrolebinding", f"{PREFIX}orchestrator", "--ignore-not-found", check=False
    )
    for name in ("team-deploy", "team-admin", "orchestrator"):
        kubectl("delete", "clusterrole", f"{PREFIX}{name}", "--ignore-not-found", check=False)


@dataclass(frozen=True)
class Hardened:
    api: KubernetesApi
    """As the orchestrator's ServiceAccount (least privilege)."""
    settings: TeamNamespaceSettings
    namespace: str
    server: str
    ca: str
    workdir: Path

    def kubeconfig_for(self, token: str, name: str) -> str:
        """A kubeconfig file holding only ``token`` (what ``PC_KUBECONFIG`` would carry)."""
        path = self.workdir / f"{name}.kubeconfig"
        path.write_text(
            deploy_kubeconfig(
                server=self.server, ca_b64=self.ca, namespace=self.namespace, token=token
            )
        )
        path.chmod(0o600)
        return str(path)


def team_pod(namespace: str, name: str) -> dict[str, Any]:
    """A pod a team app could run: restricted Pod Security, the teams pool, no API token."""
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {
            "nodeSelector": {"pathcreators.io/pool": "teams"},
            "tolerations": [
                {"key": "pathcreators.io/pool", "value": "teams", "effect": "NoSchedule"}
            ],
            "containers": [
                {
                    "name": "app",
                    "image": "busybox:1.36",
                    "command": ["sleep", "3600"],
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 1000,
                        "allowPrivilegeEscalation": False,
                        "capabilities": {"drop": ["ALL"]},
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                }
            ],
        },
    }


def _policies_active(namespace: str, orchestrator_kubeconfig: str) -> None:
    """Admission policies take a few seconds to load: wait until a projected API token is
    refused in the team namespace and the test's own scope policy refuses the orchestrator.
    (The shared cluster's own pods policy also covers team namespaces and may answer first, so
    the probe is a pod only the new rule refuses; kubectl shows one denial.)"""
    s = settings()
    names = policy_names(s)
    pod = team_pod(namespace, "policy-probe")
    pod["spec"]["volumes"] = [
        {"name": "api", "projected": {"sources": [{"serviceAccountToken": {"path": "t"}}]}}
    ]
    deadline = time.monotonic() + 90
    said = ""
    while time.monotonic() < deadline:
        pods = kubectl("apply", "--dry-run=server", "-f", "-", stdin=json.dumps(pod), check=False)
        scope = kubectl(
            "--kubeconfig",
            orchestrator_kubeconfig,
            "create",
            "namespace",
            f"{PREFIX}probe",
            "--dry-run=server",
            check=False,
        )
        said = f"{pods.stderr.strip()[:200]} / {scope.stderr.strip()[:200]}"
        projected = "projected serviceAccountToken" in pods.stderr
        if projected and f"'{names.scope}'" in scope.stderr:
            return
        time.sleep(1)
    raise AssertionError(f"the test admission policies never became active: {said}")


@pytest.fixture(scope="session")
async def hardened(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Hardened]:
    guard()
    cleanup()  # a previous run that was killed
    s = settings()
    kubectl("create", "namespace", SYSTEM_NS)
    kubectl("label", "namespace", SYSTEM_NS, f"{RUN_LABEL_KEY}={RUN_LABEL}")
    try:
        listeners = policy_names(s).listeners
        objects = [
            o
            for o in [*render_cluster_policies(s), *render_cluster_rbac(s)]
            if "namespace" not in o["metadata"]
            and o["metadata"]["name"] != listeners
            and o.get("spec", {}).get("policyName") != listeners
        ]
        for obj in objects:
            kubectl(
                "apply",
                "--server-side",
                "--field-manager=pc-sec2-tests",
                "-f",
                "-",
                stdin=json.dumps(obj),
            )
        kubectl("-n", SYSTEM_NS, "create", "serviceaccount", ORCHESTRATOR_SA)
        token = kubectl(
            "-n", SYSTEM_NS, "create", "token", ORCHESTRATOR_SA, "--duration=1h"
        ).stdout.strip()
        server = kubectl(
            "config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"
        ).stdout
        ca = kubectl(
            "config",
            "view",
            "--raw",
            "--minify",
            "-o",
            "jsonpath={.clusters[0].cluster.certificate-authority-data}",
        ).stdout
        workdir = tmp_path_factory.mktemp("pc-sec2")
        orchestrator = workdir / "orchestrator.kubeconfig"
        orchestrator.write_text(
            deploy_kubeconfig(server=server, ca_b64=ca, namespace=SYSTEM_NS, token=token)
        )
        orchestrator.chmod(0o600)
        api = DynamicKubernetesApi.from_settings(
            KubernetesSettings(
                kubernetes_kubeconfig=str(orchestrator),
                kubernetes_expected_server=f":{API_PORT}",
            )
        )
        # The orchestrator builds the team namespace as the namespace reconciler does: the
        # Namespace, its own admin binding (POST), then everything else.
        team = render_team_namespace(
            s, namespace=TEAM_NS, team_id=TEAM_ID, event_id=EVENT_ID, database_name="t_pc_sec2"
        )
        await api.apply(team[0])
        await api.create(admin_binding(s, TEAM_NS))
        for obj in team[1:]:
            await api.apply(obj)
        _policies_active(TEAM_NS, str(orchestrator))
        yield Hardened(api, s, TEAM_NS, server, ca, workdir)
    finally:
        cleanup(wait=False)
