"""The team's web address objects (HOST-02, ADR-005 "URL and TLS") and their Helm chart twin,
plus the orchestrator rights they need (E07.S4)."""

from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml

from pathcreators.deployments.routes import (
    event_hostname,
    listener_name,
    public_url,
    render_event_listener,
    render_team_route,
    team_host,
)
from pathcreators.integrations.kubernetes.team_namespace import (
    LISTENER_CHECKS,
    TeamNamespaceSettings,
    render_cluster_policies,
    render_cluster_rbac,
)

CHART = Path(__file__).resolve().parents[3] / "infra" / "helm" / "team-namespace"
TEAM = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
EVENT = uuid.UUID("00000000-0000-4000-8000-0000000000ee")
NS = f"team-bn1-lumen-{TEAM.hex}"
HOST = "lumen.bn1.apps.example.org"
GATEWAY_NS = "pathcreators-gateway"


APPS = "apps.example.org"


def event_objects(issuer: str = "letsencrypt") -> dict[str, dict[str, Any]]:
    out = render_event_listener(
        namespace=GATEWAY_NS,
        gateway_class="pathcreators",
        issuer=issuer,
        prefix="apps-",
        event_id=EVENT,
        event_slug="bn1",
        apps_domain=APPS,
    )
    return {o["kind"]: o for o in out}


def route() -> dict[str, Any]:
    return render_team_route(
        namespace=NS, host=HOST, listener_namespace=GATEWAY_NS, listener=f"apps-{EVENT.hex}"
    )


def test_names_and_urls() -> None:
    assert listener_name("apps-", EVENT) == f"apps-{EVENT.hex}"
    assert event_hostname("bn1", APPS) == "*.bn1.apps.example.org"
    assert team_host("lumen", "bn1", APPS) == HOST
    assert public_url(HOST, None) == f"https://{HOST}"
    assert public_url(HOST, 443) == f"https://{HOST}"
    assert public_url(HOST, 59023) == f"https://{HOST}:59023"


def test_the_event_listener_admits_only_this_events_team_namespaces() -> None:
    o = event_objects()
    cert = o["Certificate"]
    assert cert["metadata"]["namespace"] == GATEWAY_NS
    assert cert["metadata"]["name"] == f"apps-{EVENT.hex}"
    assert cert["spec"]["secretName"] == f"apps-{EVENT.hex}-tls"
    for obj in o.values():  # what the listeners policy reads
        assert obj["metadata"]["labels"]["pathcreators.io/event"] == str(EVENT)
        assert obj["metadata"]["labels"]["pathcreators.io/event-slug"] == "bn1"
    assert cert["spec"]["dnsNames"] == ["*.bn1.apps.example.org"]
    assert cert["spec"]["issuerRef"] == {
        "group": "cert-manager.io",
        "kind": "ClusterIssuer",
        "name": "letsencrypt",
    }
    gateway = o["Gateway"]
    assert gateway["metadata"]["namespace"] == GATEWAY_NS
    assert gateway["metadata"]["name"] == f"apps-{EVENT.hex}"
    # Its own Gateway of the shared class (merged onto the shared Envoy fleet), Gateway API v1
    # only: DOKS's managed CRDs are v1.2.1, without ListenerSet or allowedListeners.
    assert gateway["apiVersion"] == "gateway.networking.k8s.io/v1"
    assert gateway["spec"]["gatewayClassName"] == "pathcreators"
    assert set(gateway["spec"]) == {"gatewayClassName", "listeners"}
    # The platform's ClientTrafficPolicy (PROXY protocol, TLS 1.2+) selects it by this label.
    assert gateway["metadata"]["labels"]["pathcreators.io/edge"] == "shared"
    [https] = gateway["spec"]["listeners"]
    assert (https["name"], https["protocol"], https["port"], https["hostname"]) == (
        "https",
        "HTTPS",
        443,
        "*.bn1.apps.example.org",
    )
    assert https["tls"]["mode"] == "Terminate"
    assert https["tls"]["certificateRefs"] == [
        {"group": "", "kind": "Secret", "name": cert["spec"]["secretName"]}
    ]
    selector = https["allowedRoutes"]["namespaces"]
    assert selector["from"] == "Selector"
    assert selector["selector"]["matchLabels"] == {
        "pathcreators.io/team-routes": "allowed",
        "pathcreators.io/event": str(EVENT),
    }
    assert https["allowedRoutes"]["kinds"] == [
        {"group": "gateway.networking.k8s.io", "kind": "HTTPRoute"}
    ]


def test_the_route_sends_the_team_hostname_to_its_web_service() -> None:
    r = route()
    assert r["metadata"]["namespace"] == NS
    assert r["spec"]["hostnames"] == [HOST]
    [parent] = r["spec"]["parentRefs"]
    assert parent == {
        "group": "gateway.networking.k8s.io",
        "kind": "Gateway",
        "namespace": GATEWAY_NS,
        "name": f"apps-{EVENT.hex}",
        "sectionName": "https",
    }
    assert r["spec"]["rules"] == [
        {"backendRefs": [{"group": "", "kind": "Service", "name": "web", "port": 80}]}
    ]


def test_the_orchestrator_gets_routes_and_listeners_and_the_deploy_identity_doesnt() -> None:
    s = TeamNamespaceSettings()
    rbac = {(o["kind"], o["metadata"]["name"]): o for o in render_cluster_rbac(s)}
    admin = rbac[("ClusterRole", "pathcreators-team-admin")]["rules"]
    assert any("httproutes" in r["resources"] for r in admin)
    deploy = rbac[("ClusterRole", "pathcreators-team-deploy")]["rules"]
    assert not any("httproutes" in r["resources"] for r in deploy)
    role = rbac[("Role", "pathcreators-orchestrator-listeners")]
    assert role["metadata"]["namespace"] == GATEWAY_NS
    assert {r for rule in role["rules"] for r in rule["resources"]} == {
        "gateways",
        "certificates",
    }
    # Server-side apply and read back; never list, update or delete.
    assert all(rule["verbs"] == ["get", "create", "patch"] for rule in role["rules"])
    binding = rbac[("RoleBinding", "pathcreators-orchestrator-listeners")]
    assert binding["metadata"]["namespace"] == GATEWAY_NS
    assert binding["roleRef"] == {
        "apiGroup": "rbac.authorization.k8s.io",
        "kind": "Role",
        "name": "pathcreators-orchestrator-listeners",
    }
    assert binding["subjects"][0]["name"] == "pathcreators-worker"


def test_the_scope_policy_allows_only_listeners_outside_team_namespaces() -> None:
    policies = {
        (o["kind"], o["metadata"]["name"]): o
        for o in render_cluster_policies(TeamNamespaceSettings())
    }
    name = "pathcreators-team-orchestrator-scope"
    scope = policies[("ValidatingAdmissionPolicy", name)]["spec"]["validations"][0]
    expression = scope["expression"]
    assert f"request.namespace == '{GATEWAY_NS}'" in expression
    assert "request.resource.resource == 'gateways'" in expression
    assert "listenersets" not in expression
    assert "request.resource.resource == 'certificates'" in expression
    assert "rolebindings" not in expression


def test_the_listeners_policy_is_parameterised_and_fails_closed() -> None:
    s = TeamNamespaceSettings(
        team_namespace_apps_domain=APPS, team_namespace_listener_issuers=["a", "b"]
    )
    objs = {
        (o["kind"], o["metadata"]["name"]): o
        for o in [*render_cluster_policies(s), *render_cluster_rbac(s)]
    }
    name = "pathcreators-team-orchestrator-listeners"
    policy = objs[("ValidatingAdmissionPolicy", name)]["spec"]
    binding = objs[("ValidatingAdmissionPolicyBinding", name)]["spec"]
    params = objs[("ConfigMap", name)]
    assert policy["paramKind"] == {"apiVersion": "v1", "kind": "ConfigMap"}
    assert policy["failurePolicy"] == "Fail"
    assert binding["validationActions"] == ["Deny"]
    assert binding["paramRef"] == {
        "name": name,
        "namespace": GATEWAY_NS,
        "parameterNotFoundAction": "Deny",
    }
    assert params["metadata"]["namespace"] == GATEWAY_NS
    assert params["data"] == {
        "appsDomain": APPS,
        "gatewayClass": "pathcreators",
        "issuers": "a,b",
        "listenerPrefix": "apps-",
    }
    assert policy["matchConstraints"]["namespaceSelector"] == {
        "matchLabels": {"kubernetes.io/metadata.name": GATEWAY_NS}
    }
    ops = {op for r in policy["matchConstraints"]["resourceRules"] for op in r["operations"]}
    assert ops == {"CREATE", "UPDATE", "DELETE"}
    assert policy["matchConditions"][0]["expression"].endswith(
        "'system:serviceaccount:pathcreators-system:pathcreators-worker'"
    )
    checks = " ".join(e for e, _ in LISTENER_CHECKS)
    for needle in (
        "oldObject.metadata.name.startsWith(params.data.listenerPrefix)",
        "object.spec.dnsNames == [variables.host]",
        "object.spec.secretName == variables.secret",
        "params.data.issuers.split(',')",
        "object.spec.gatewayClassName == params.data.gatewayClass",
        "size(object.spec.listeners) == 1",
        "!has(object.spec.addresses)",
        "object.metadata.labels['pathcreators.io/edge'] == 'shared'",
        "l.name == 'https' && l.port == 443",
        "!has(object.spec.backendTLS)",
        "!has(l.tls.options)",
        "size(l.allowedRoutes.kinds) == 1",
        "k.kind == 'HTTPRoute'",
        "matchLabels['pathcreators.io/event'] == variables.event",
    ):
        assert needle in checks
    assert len(policy["validations"]) == len(LISTENER_CHECKS)


# --- chart twin -----------------------------------------------------------------------------


def _helm(tmp_path: Path, values: dict[str, Any]) -> list[dict[str, Any]]:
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
    return [d for d in yaml.safe_load_all(out) if d]


@pytest.mark.parametrize("issuer", ["letsencrypt", "pathcreators-local-ca"])
def test_chart_event_mode_matches_code(tmp_path: Path, issuer: str) -> None:
    docs = _helm(
        tmp_path,
        {
            "mode": "event",
            "event": {"id": str(EVENT), "slug": "bn1"},
            "listeners": {
                "namespace": GATEWAY_NS,
                "gatewayClass": "pathcreators",
                "issuer": issuer,
                "prefix": "apps-",
                "appsDomain": APPS,
            },
        },
    )
    assert {d["kind"]: d for d in docs} == event_objects(issuer)


def test_chart_team_mode_renders_the_route_when_asked(tmp_path: Path) -> None:
    docs = _helm(
        tmp_path,
        {
            "mode": "team",
            "team": {
                "namespace": NS,
                "teamId": str(TEAM),
                "eventId": str(EVENT),
                "database": "t_db",
            },
            "route": {"host": HOST},
        },
    )
    [found] = [d for d in docs if d["kind"] == "HTTPRoute"]
    assert found == route()


def test_gateways_of_the_shared_class_live_only_next_to_the_shared_gateway() -> None:
    # Every Gateway of the class is merged onto the shared Envoy fleet and load balancer, so
    # the class is fenced to one namespace for everyone, not only the orchestrator.
    s = TeamNamespaceSettings()
    objs = {(o["kind"], o["metadata"]["name"]): o for o in render_cluster_policies(s)}
    name = "pathcreators-team-gateway-class"
    policy = objs[("ValidatingAdmissionPolicy", name)]["spec"]
    binding = objs[("ValidatingAdmissionPolicyBinding", name)]["spec"]
    assert binding["validationActions"] == ["Deny"]
    assert policy["failurePolicy"] == "Fail"
    assert "matchConditions" not in policy  # every user
    assert "namespaceSelector" not in policy["matchConstraints"]  # every namespace
    [rule] = policy["matchConstraints"]["resourceRules"]
    assert rule["resources"] == ["gateways"]
    assert set(rule["operations"]) == {"CREATE", "UPDATE"}
    [check] = policy["validations"]
    assert check["expression"] == (
        f"object.spec.gatewayClassName != 'pathcreators' || request.namespace == '{GATEWAY_NS}'"
    )
