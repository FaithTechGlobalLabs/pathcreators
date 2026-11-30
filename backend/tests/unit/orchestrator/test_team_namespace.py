"""The team namespace template (ADR-005) and its Helm chart twin.

The orchestrator renders the objects in code; ``infra/helm/team-namespace`` packages the same
objects for operators. ``test_chart_matches_code_*`` renders the chart with ``helm template``
and fails on any difference, so the two can't drift apart.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml

from pathcreators.integrations.kubernetes.team_namespace import (
    TeamNamespaceSettings,
    deploy_kubeconfig,
    render_cluster_policies,
    render_cluster_rbac,
    render_db_secret,
    render_team_namespace,
)

CHART = Path(__file__).resolve().parents[4] / "infra" / "helm" / "team-namespace"
TEAM = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
EVENT = uuid.UUID("00000000-0000-4000-8000-0000000000ee")
NS = f"team-bn1-lumen-{TEAM.hex}"
DB = f"t_bn1_lumen_{TEAM.hex}"


def objects(s: TeamNamespaceSettings | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    out = render_team_namespace(
        s or TeamNamespaceSettings(), namespace=NS, team_id=TEAM, event_id=EVENT, database_name=DB
    )
    return {(o["kind"], o["metadata"]["name"]): o for o in out}


def test_namespace_labels_and_annotation() -> None:
    ns = objects()[("Namespace", NS)]
    labels = ns["metadata"]["labels"]
    assert labels["pathcreators.io/kind"] == "team"
    assert labels["pathcreators.io/event"] == str(EVENT)
    assert labels["pathcreators.io/team"] == str(TEAM)
    assert labels["pathcreators.io/team-routes"] == "allowed"
    assert labels["pod-security.kubernetes.io/enforce"] == "restricted"
    # Team namespaces never opt in to platform monitoring (observability.md).
    assert "pathcreators.io/monitoring" not in labels
    assert ns["metadata"]["annotations"] == {"pathcreators.io/db": DB}


def test_quota_has_no_load_balancers_node_ports_or_volumes() -> None:
    hard = objects()[("ResourceQuota", "team")]["spec"]["hard"]
    assert hard["services.loadbalancers"] == "0"
    assert hard["services.nodeports"] == "0"
    assert hard["persistentvolumeclaims"] == "0"
    assert hard["pods"] == "4"


def test_network_policies_deny_by_default_and_exclude_private_ranges() -> None:
    o = objects()
    deny = o[("NetworkPolicy", "default-deny")]["spec"]
    assert deny == {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}
    internet = o[("NetworkPolicy", "allow-internet-https")]["spec"]["egress"][0]
    block = internet["to"][0]["ipBlock"]
    assert block["cidr"] == "0.0.0.0/0"
    # API server, kubelet (node addresses), other pods and cloud metadata all live in these.
    for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"):
        assert cidr in block["except"]
    assert "169.254.0.0/16" in block["except"]  # 169.254.169.254, the metadata endpoint
    assert {p["port"] for p in internet["ports"]} == {80, 443}
    db = o[("NetworkPolicy", "allow-teams-db")]["spec"]["egress"][0]
    assert db["ports"] == [{"protocol": "TCP", "port": 5432}]


def test_teams_db_by_cidr_on_digitalocean() -> None:
    s = TeamNamespaceSettings(
        team_namespace_teams_db_cidr="10.110.0.7/32", team_namespace_teams_db_port=25060
    )
    db = objects(s)[("NetworkPolicy", "allow-teams-db")]["spec"]["egress"][0]
    assert db["to"] == [{"ipBlock": {"cidr": "10.110.0.7/32"}}]
    assert db["ports"] == [{"protocol": "TCP", "port": 25060}]


def cluster(s: TeamNamespaceSettings | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    s = s or TeamNamespaceSettings()
    return {
        (o["kind"], o["metadata"]["name"]): o
        for o in [*render_cluster_policies(s), *render_cluster_rbac(s)]
    }


def verbs_on(rules: list[dict[str, Any]], resource: str) -> set[str]:
    return {v for r in rules if resource in r["resources"] for v in r["verbs"]}


def test_service_accounts_mount_no_token_and_deploy_role_is_narrow() -> None:
    o = objects()
    assert o[("ServiceAccount", "default")]["automountServiceAccountToken"] is False
    assert o[("ServiceAccount", "deploy")]["automountServiceAccountToken"] is False
    assert ("Role", "deploy") not in o  # a ClusterRole, bound here only
    binding = o[("RoleBinding", "deploy")]
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "deploy", "namespace": NS}]
    assert binding["roleRef"]["name"] == "pathcreators-team-deploy"
    rules = cluster()[("ClusterRole", "pathcreators-team-deploy")]["rules"]
    resources = {r for rule in rules for r in rule["resources"]}
    for forbidden in (
        "secrets",
        "pods/exec",
        "roles",
        "rolebindings",
        "networkpolicies",
        "resourcequotas",
        "limitranges",
        "httproutes",
        "serviceaccounts",
    ):
        assert forbidden not in resources
    verbs = {v for rule in rules for v in rule["verbs"]}
    assert not verbs & {"escalate", "bind", "impersonate", "*"}


def test_orchestrator_is_bound_in_the_namespace_first() -> None:
    out = render_team_namespace(
        TeamNamespaceSettings(), namespace=NS, team_id=TEAM, event_id=EVENT, database_name=DB
    )
    assert [o["kind"] for o in out[:2]] == ["Namespace", "RoleBinding"]
    binding = out[1]
    assert binding["metadata"]["name"] == "pathcreators-orchestrator"
    assert binding["roleRef"]["name"] == "pathcreators-team-admin"
    assert binding["subjects"] == [
        {
            "kind": "ServiceAccount",
            "name": "pathcreators-worker",
            "namespace": "pathcreators-system",
        }
    ]


def test_orchestrator_rbac_is_least_privilege() -> None:
    c = cluster()
    wide = c[("ClusterRole", "pathcreators-orchestrator")]["rules"]
    assert verbs_on(wide, "namespaces") == {"get", "list", "watch", "create", "patch", "delete"}
    assert verbs_on(wide, "rolebindings") == {"create"}
    [bind] = [r for r in wide if "clusterroles" in r["resources"]]
    assert bind["verbs"] == ["bind"]
    assert bind["resourceNames"] == ["pathcreators-team-deploy", "pathcreators-team-admin"]
    everything = {r for rule in wide for r in rule["resources"]}
    for absent in ("secrets", "pods", "deployments", "serviceaccounts/token", "roles", "*"):
        assert absent not in everything
    assert not any("*" in r["verbs"] or "escalate" in r["verbs"] for r in wide)
    admin = c[("ClusterRole", "pathcreators-team-admin")]["rules"]
    secrets = [r for r in admin if "secrets" in r["resources"]]
    assert {v for r in secrets if "resourceNames" not in r for v in r["verbs"]} == {"create"}
    assert all(r["resourceNames"] == ["team-db"] for r in secrets if "resourceNames" in r)
    [token] = [r for r in admin if "serviceaccounts/token" in r["resources"]]
    assert token["resourceNames"] == ["deploy"]
    for absent in ("pods", "deployments", "roles", "clusterroles", "namespaces"):
        assert absent not in {r for rule in admin for r in rule["resources"]}
    crb = c[("ClusterRoleBinding", "pathcreators-orchestrator")]
    assert crb["subjects"][0]["name"] == "pathcreators-worker"


def test_cluster_policies() -> None:
    c = cluster()
    services = c[("ValidatingAdmissionPolicy", "pathcreators-team-services")]["spec"]
    exprs = " ".join(v["expression"] for v in services["validations"])
    assert "ExternalName" in exprs
    assert "externalIPs" in exprs
    assert services["matchConstraints"]["namespaceSelector"] == {
        "matchLabels": {"pathcreators.io/kind": "team"}
    }
    pods = c[("ValidatingAdmissionPolicy", "pathcreators-team-pods")]["spec"]
    assert any("automountServiceAccountToken" in v["expression"] for v in pods["validations"])
    scope = c[("ValidatingAdmissionPolicy", "pathcreators-team-orchestrator-scope")]["spec"]
    assert scope["matchConditions"][0]["expression"] == (
        "request.userInfo.username == "
        "'system:serviceaccount:pathcreators-system:pathcreators-worker'"
    )
    assert "*/*" in scope["matchConstraints"]["resourceRules"][0]["resources"]
    for name in ("pods", "services", "orchestrator-scope"):
        binding = c[("ValidatingAdmissionPolicyBinding", f"pathcreators-team-{name}")]["spec"]
        assert binding["validationActions"] == ["Deny"]


def test_pods_policy_refuses_projected_api_tokens() -> None:
    """F-09: the pods policy also refuses a projected serviceAccountToken volume (proven on the
    cluster in tests/db/k8s_hardening)."""
    pods = cluster()[("ValidatingAdmissionPolicy", "pathcreators-team-pods")]["spec"]
    exprs = [v["expression"] for v in pods["validations"]]
    assert any("v.projected.sources.all(src, !has(src.serviceAccountToken))" in e for e in exprs)


def test_scope_policy_pins_restricted_and_rolebinding_subjects() -> None:
    """F-06: the orchestrator can't relax Pod Security on a team namespace or bind a role to
    anyone but the namespace's deploy ServiceAccount (deploy role) or itself (admin role)."""
    scope = cluster()[("ValidatingAdmissionPolicy", "pathcreators-team-orchestrator-scope")]
    exprs = " ".join(v["expression"] for v in scope["spec"]["validations"])
    assert "labels['pod-security.kubernetes.io/enforce'] == 'restricted'" in exprs
    assert "labels['pod-security.kubernetes.io/enforce-version'] == 'latest'" in exprs
    assert (
        "object.roleRef.name == 'pathcreators-team-deploy' && object.subjects.all(sub, "
        "sub.kind == 'ServiceAccount' && sub.name == 'deploy' && has(sub.namespace) && "
        "sub.namespace == request.namespace)"
    ) in exprs
    assert (
        "object.roleRef.name == 'pathcreators-team-admin' && object.subjects.all(sub, "
        "sub.kind == 'ServiceAccount' && sub.name == 'pathcreators-worker' && "
        "has(sub.namespace) && sub.namespace == 'pathcreators-system')"
    ) in exprs


def test_db_secret_uses_verify_full_and_carries_the_ca() -> None:
    secret = render_db_secret(
        namespace=NS,
        host="db.example",
        port=5432,
        database=DB,
        role=DB,
        password="pw-x",
        ca_pem="CA",
    )
    data = {k: base64.b64decode(v).decode() for k, v in secret["data"].items()}
    assert data["database_url"].startswith(f"postgresql://{DB}:pw-x@db.example:5432/{DB}?")
    assert "sslmode=verify-full" in data["database_url"]
    assert "sslrootcert=/etc/team-db/ca.crt" in data["database_url"]
    assert data["PGSSLMODE"] == "verify-full"
    assert data["ca.crt"] == "CA"
    assert secret["metadata"]["name"] == "team-db"


def test_deploy_kubeconfig_is_scoped_to_the_namespace() -> None:
    doc = yaml.safe_load(
        deploy_kubeconfig(server="https://k:6443", ca_b64="Q0E=", namespace=NS, token="tok")
    )
    assert doc["contexts"][0]["context"]["namespace"] == NS
    assert doc["users"][0]["user"] == {"token": "tok"}


# --- chart twin -----------------------------------------------------------------------------


def _values(s: TeamNamespaceSettings, mode: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "team": {"namespace": NS, "teamId": str(TEAM), "eventId": str(EVENT), "database": DB},
        "quota": s.team_namespace_quota,
        "container": {
            "defaultRequest": s.team_namespace_container_default_request,
            "defaultLimit": s.team_namespace_container_default_limit,
            "max": s.team_namespace_container_max,
        },
        "gateway": {
            "namespace": s.team_namespace_gateway_namespace,
            "podLabels": s.team_namespace_gateway_pod_labels,
        },
        "dns": {
            "namespace": s.team_namespace_dns_namespace,
            "podLabels": s.team_namespace_dns_pod_labels,
        },
        "teamsDb": {
            "cidr": s.team_namespace_teams_db_cidr or "",
            "namespace": s.team_namespace_teams_db_namespace,
            "podLabels": s.team_namespace_teams_db_pod_labels,
            "port": s.team_namespace_teams_db_port,
        },
        "internet": {
            "ports": s.team_namespace_internet_ports,
            "except": s.team_namespace_internet_except,
        },
        "pool": s.team_namespace_pool,
        "extraLabels": s.team_namespace_extra_labels,
        "policies": {
            "prefix": s.team_namespace_policy_prefix,
            "namespaceSelector": s.team_namespace_policy_selector,
        },
        "rbac": {"prefix": s.team_namespace_rbac_prefix},
        "orchestrator": {
            "serviceAccount": s.team_namespace_orchestrator_service_account,
            "namespace": s.team_namespace_orchestrator_namespace,
        },
    }


def _helm(values: dict[str, Any], tmp_path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    helm = shutil.which("helm")
    if helm is None:
        pytest.skip("helm is not installed")
    file = tmp_path / "values.json"
    file.write_text(json.dumps(values))
    out = subprocess.run(  # noqa: S603
        [helm, "template", "x", str(CHART), "-f", str(file)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    docs = [d for d in yaml.safe_load_all(out) if d]
    return {(d["kind"], d["metadata"]["name"]): d for d in docs}


VARIANTS = {
    "defaults": TeamNamespaceSettings(),
    "digitalocean": TeamNamespaceSettings(
        team_namespace_teams_db_cidr="10.110.0.7/32",
        team_namespace_teams_db_port=25060,
        team_namespace_internet_except=[
            *TeamNamespaceSettings().team_namespace_internet_except,
            "203.0.113.9/32",
        ],
    ),
    "test-run": TeamNamespaceSettings(
        team_namespace_extra_labels={"pathcreators.io/test-run": "pc-e07s1"},
        team_namespace_policy_prefix="pc-e07s1-team-",
        # Helm merges maps into the chart's defaults, so overrides keep the default keys.
        team_namespace_policy_selector={
            "pathcreators.io/kind": "team",
            "pathcreators.io/test-run": "pc-e07s1",
        },
        team_namespace_quota={**TeamNamespaceSettings().team_namespace_quota, "pods": "2"},
        team_namespace_pool="other",
        team_namespace_rbac_prefix="pc-e07s1-",
        team_namespace_orchestrator_service_account="pc-e07s1-orchestrator",
        team_namespace_orchestrator_namespace="pc-e07s1-system",
    ),
}


@pytest.mark.parametrize("variant", list(VARIANTS))
def test_chart_matches_code_team(variant: str, tmp_path: Path) -> None:
    s = VARIANTS[variant]
    assert _helm(_values(s, "team"), tmp_path) == objects(s)


@pytest.mark.parametrize("variant", list(VARIANTS))
def test_chart_matches_code_cluster(variant: str, tmp_path: Path) -> None:
    s = VARIANTS[variant]
    assert _helm(_values(s, "cluster"), tmp_path) == cluster(s)
