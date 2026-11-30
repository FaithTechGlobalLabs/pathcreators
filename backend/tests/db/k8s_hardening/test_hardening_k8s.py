"""F-03, F-06 and F-09 proven against the real API server (see ``conftest.py``).

* F-06: a compromised orchestrator can't relax Pod Security on a team namespace, and can't use
  its ``bind`` right to give itself the deploy role or give the team the admin role.
* F-09: no pod in a team namespace can mount a Kubernetes API token through a projected
  volume, and an ordinary pod gets none.
* F-03: recreating the ``deploy`` ServiceAccount (what the sync job does after a member leaves)
  makes every token minted before it useless, and the platform's own use of that identity
  (E10.S2's log reader) carries on with fresh tokens.

Each of these failed before its fix: the API server admitted the relabel, the bindings and the
projected-token pod, and rotation didn't exist.
"""

from __future__ import annotations

import asyncio
import copy
import json
import time
import uuid
from typing import Any

import pytest

from pathcreators.integrations.github import InMemoryGitHubClient
from pathcreators.integrations.kubernetes import KubernetesError, ObjectRef
from pathcreators.integrations.kubernetes.logs import DeployTokenLogReader
from pathcreators.integrations.kubernetes.team_namespace import (
    admin_binding,
    rbac_names,
    render_team_namespace,
)
from pathcreators.orchestrator.framework import EnvironmentSpec
from pathcreators.team_repos.settings import TeamRepoSettings
from pathcreators.team_repos.sync import RepositoryWorker
from tests.db.k8s.conftest import kubectl
from tests.db.k8s_hardening.conftest import (
    EVENT_ID,
    ORCHESTRATOR_SA,
    SYSTEM_NS,
    TEAM_ID,
    Hardened,
    team_pod,
)

pytestmark = pytest.mark.k8s


async def refused(call: Any, words: str) -> None:
    with pytest.raises(KubernetesError) as err:
        await call
    assert err.value.status in (403, 422), (err.value.status, err.value.message)
    assert words in err.value.message, err.value.message


def namespace_object(h: Hardened) -> dict[str, Any]:
    return render_team_namespace(
        h.settings,
        namespace=h.namespace,
        team_id=TEAM_ID,
        event_id=EVENT_ID,
        database_name="t_pc_sec2",
    )[0]


def binding(h: Hardened, name: str, role: str, subject: dict[str, str]) -> dict[str, Any]:
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": {"name": name, "namespace": h.namespace},
        "subjects": [subject],
        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": role},
    }


# --- F-06 --------------------------------------------------------------------------------------


async def test_the_orchestrator_cant_relax_pod_security(hardened: Hardened) -> None:
    h = hardened
    privileged = namespace_object(h)
    privileged["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] = "privileged"
    await refused(h.api.apply(privileged), "keeps Pod Security enforce=restricted")
    pinned = namespace_object(h)
    pinned["metadata"]["labels"]["pod-security.kubernetes.io/enforce-version"] = "v1.24"
    await refused(h.api.apply(pinned), "keeps Pod Security enforce=restricted")
    # A brand-new namespace without it is refused too, even with the team labels.
    fresh = copy.deepcopy(namespace_object(h))
    fresh["metadata"]["name"] = "pc-sec2-team-b"
    del fresh["metadata"]["labels"]["pod-security.kubernetes.io/enforce"]
    await refused(h.api.apply(fresh), "keeps Pod Security enforce=restricted")
    # The template's own namespace is still accepted, and the label is unchanged.
    await h.api.apply(namespace_object(h))
    labels = json.loads(kubectl("get", "namespace", h.namespace, "-o", "json").stdout)["metadata"][
        "labels"
    ]
    assert labels["pod-security.kubernetes.io/enforce"] == "restricted"


async def test_rolebindings_name_only_the_teams_own_identities(hardened: Hardened) -> None:
    h = hardened
    names = rbac_names(h.settings)
    me = {"kind": "ServiceAccount", "name": ORCHESTRATOR_SA, "namespace": SYSTEM_NS}
    deploy = {"kind": "ServiceAccount", "name": "deploy", "namespace": h.namespace}
    words = "may only bind the deploy role"
    # The orchestrator gives itself the deploy role (pods, exec-free but workloads anywhere).
    await refused(h.api.create(binding(h, "self", names.deploy, me)), words)
    # ... or gives the team's deploy identity its own admin role.
    await refused(h.api.create(binding(h, "escalate", names.admin, deploy)), words)
    # ... or binds the deploy role to an identity from another namespace, or to a group.
    elsewhere = {"kind": "ServiceAccount", "name": "deploy", "namespace": SYSTEM_NS}
    await refused(h.api.create(binding(h, "elsewhere", names.deploy, elsewhere)), words)
    group = {
        "kind": "Group",
        "name": "system:serviceaccounts",
        "apiGroup": "rbac.authorization.k8s.io",
    }
    await refused(h.api.create(binding(h, "group", names.deploy, group)), words)
    # Changing the existing deploy binding's subject is refused as well.
    hijack = binding(h, "deploy", names.deploy, me)
    await refused(h.api.apply(hijack), words)
    # The template's two bindings are still accepted.
    await h.api.apply(binding(h, "deploy", names.deploy, deploy))
    await h.api.apply(admin_binding(h.settings, h.namespace))


# --- F-09 --------------------------------------------------------------------------------------


def with_projected_token(pod: dict[str, Any], account: str) -> dict[str, Any]:
    pod = copy.deepcopy(pod)
    pod["spec"]["serviceAccountName"] = account
    pod["spec"]["volumes"] = [
        {
            "name": "api",
            "projected": {
                "sources": [{"serviceAccountToken": {"path": "token", "expirationSeconds": 3600}}]
            },
        }
    ]
    pod["spec"]["containers"][0]["volumeMounts"] = [
        {"name": "api", "mountPath": "/var/run/secrets/tokens", "readOnly": True}
    ]
    return pod


def server_dry_run(obj: dict[str, Any]) -> Any:
    return kubectl(
        "apply", "--dry-run=server", "-o", "json", "-f", "-", stdin=json.dumps(obj), check=False
    )


async def test_team_pods_cant_mount_an_api_token(hardened: Hardened) -> None:
    ns = hardened.namespace
    for account in ("default", "deploy"):
        result = server_dry_run(with_projected_token(team_pod(ns, f"steal-{account}"), account))
        assert result.returncode != 0, f"a projected {account} token was admitted"
        assert "projected serviceAccountToken" in result.stderr, result.stderr
    pod = with_projected_token(team_pod(ns, "steal"), "deploy")
    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "steal", "namespace": ns},
        "spec": {
            "selector": {"matchLabels": {"app": "steal"}},
            "template": {"metadata": {"labels": {"app": "steal"}}, "spec": pod["spec"]},
        },
    }
    result = server_dry_run(deployment)
    assert result.returncode != 0
    assert "projected serviceAccountToken" in result.stderr, result.stderr

    # An ordinary team pod is admitted and the API server gives it no token volume at all.
    plain = server_dry_run(team_pod(ns, "plain"))
    assert plain.returncode == 0, plain.stderr
    admitted = json.loads(plain.stdout)
    volumes = admitted["spec"].get("volumes") or []
    assert not any(
        "serviceAccountToken" in src
        for v in volumes
        for src in (v.get("projected") or {}).get("sources", [])
    ), volumes


# --- F-03 --------------------------------------------------------------------------------------


def can_list_deployments(kubeconfig: str, namespace: str) -> tuple[bool, str]:
    result = kubectl("--kubeconfig", kubeconfig, "-n", namespace, "get", "deployments", check=False)
    return result.returncode == 0, result.stderr


async def test_recreating_the_deploy_identity_revokes_old_tokens(hardened: Hardened) -> None:
    h = hardened
    old = await h.api.create_token(h.namespace, "deploy", seconds=3600, audiences=None)
    old_kc = h.kubeconfig_for(old, "old")
    ok, err = can_list_deployments(old_kc, h.namespace)
    assert ok, err

    # What the sync job does after a member leaves (RepositoryWorker._recreate_deploy_account),
    # as the orchestrator's least-privilege identity.
    worker = RepositoryWorker(
        InMemoryGitHubClient(),
        h.api,
        TeamRepoSettings(),
        org="faithtech-local",
        template="pathcreators-template",
        namespace_settings=h.settings,
    )
    spec = EnvironmentSpec(
        environment_id=uuid.uuid4(),
        team_id=TEAM_ID,
        event_id=EVENT_ID,
        team_name="Sec Two",
        event_name="Hardening",
        namespace=h.namespace,
        database_name="t_pc_sec2",
    )
    before = await h.api.get(ObjectRef("v1", "ServiceAccount", "deploy", h.namespace))
    await worker._recreate_deploy_account(spec)  # the rotation step itself
    after = await h.api.get(ObjectRef("v1", "ServiceAccount", "deploy", h.namespace))
    assert before
    assert after
    assert after["metadata"]["uid"] != before["metadata"]["uid"]
    assert after.get("automountServiceAccountToken") is False

    deadline = time.monotonic() + 30
    while True:
        ok, err = can_list_deployments(old_kc, h.namespace)
        if not ok:
            break
        assert time.monotonic() < deadline, "the old deploy token still works"
        await asyncio.sleep(1)
    assert "Unauthorized" in err or "provide credentials" in err, err

    new = await h.api.create_token(h.namespace, "deploy", seconds=3600, audiences=None)
    ok, err = can_list_deployments(h.kubeconfig_for(new, "new"), h.namespace)
    assert ok, err
    # The new identity has exactly the old one's rights: still nothing outside the namespace.
    ok, _ = can_list_deployments(h.kubeconfig_for(new, "new"), SYSTEM_NS)
    assert not ok

    # E10.S2's log reader mints its own deploy tokens from the worker: still works.
    reader = DeployTokenLogReader(h.api)
    try:
        logs = await reader.recent_logs(h.namespace, tail_lines=10, limit_bytes=4096, max_pods=2)
    finally:
        reader.close()
    assert logs.pods == []
