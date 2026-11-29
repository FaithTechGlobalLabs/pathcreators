"""The shared Gateway chart installed by Terraform (cluster-addons, ADR-012)."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

import pytest
import yaml

from conftest import REPO_ROOT, by_kind

CHART = REPO_ROOT / "infra/terraform/modules/cluster-addons/charts/platform-gateway"
ZONE = "staging.pathcreators.faithtech.com"


def render(*extra: str) -> list[dict[str, Any]]:
    if shutil.which("helm") is None:
        pytest.skip("helm is not installed")
    out = subprocess.run(
        [
            "helm",
            "template",
            "pg",
            str(CHART),
            "--namespace",
            "pathcreators-gateway",
            "--set",
            f"domain={ZONE}",
            "--set",
            "sourceCIDRs[0]=10.110.0.0/20",
            *extra,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def test_platform_listeners_admit_only_platform_routes_and_apps_only_team_routes() -> None:
    gateway = by_kind(render(), "Gateway")["pathcreators"]
    listeners = {listener["name"]: listener for listener in gateway["spec"]["listeners"]}
    assert listeners["https-apex"]["hostname"] == ZONE
    assert listeners["https-services"]["hostname"] == f"*.{ZONE}"
    assert listeners["https-apps"]["hostname"] == f"*.apps.{ZONE}"
    platform = {"kubernetes.io/metadata.name": "pathcreators-system"}
    for name in ("https-apex", "https-services"):
        assert listeners[name]["allowedRoutes"]["namespaces"]["selector"]["matchLabels"] == platform
    apps = listeners["https-apps"]["allowedRoutes"]["namespaces"]["selector"]["matchLabels"]
    assert apps == {"pathcreators.io/team-routes": "allowed"}
    assert listeners["http"]["allowedRoutes"]["namespaces"]["from"] == "Same"


def test_per_event_listener_sets_attach_only_from_the_gateways_namespace() -> None:
    gateway = by_kind(render(), "Gateway")["pathcreators"]
    # E07.S4 / ADR-005: each event's ListenerSet lives next to the Gateway, nowhere else.
    assert gateway["spec"]["allowedListeners"] == {"namespaces": {"from": "Same"}}


def test_certificates_cover_the_zone_and_team_apps() -> None:
    certs = by_kind(render(), "Certificate")
    assert certs["pathcreators-wildcard"]["spec"]["dnsNames"] == [ZONE, f"*.{ZONE}"]
    assert certs["pathcreators-apps"]["spec"]["dnsNames"] == [f"*.apps.{ZONE}"]


def test_only_the_load_balancer_range_may_connect_to_envoy() -> None:
    policy = by_kind(render(), "NetworkPolicy")["pathcreators-gateway-sources"]
    assert policy["metadata"]["namespace"] == "envoy-gateway-system"
    assert policy["spec"]["podSelector"]["matchLabels"] == {"pathcreators.io/role": "gateway-proxy"}
    (rule,) = policy["spec"]["ingress"]
    assert rule["from"] == [{"ipBlock": {"cidr": "10.110.0.0/20"}}]


def test_proxy_protocol_is_required_only_when_enabled() -> None:
    off = by_kind(render(), "ClientTrafficPolicy")["pathcreators"]["spec"]
    assert "proxyProtocol" not in off
    on = by_kind(render("--set", "proxyProtocol=true"), "ClientTrafficPolicy")["pathcreators"][
        "spec"
    ]
    assert on["proxyProtocol"] == {"optional": False}
    # Client-sent X-Forwarded-For is never trusted.
    assert on["clientIPDetection"]["xForwardedFor"]["numTrustedHops"] == 0


def test_envoy_keeps_the_client_address_and_a_fixed_service_name() -> None:
    proxy = by_kind(render(), "EnvoyProxy")["pathcreators"]["spec"]["provider"]["kubernetes"]
    assert proxy["envoyService"]["externalTrafficPolicy"] == "Local"
    assert proxy["envoyService"]["name"] == "pathcreators-gateway"
    labels = proxy["envoyDeployment"]["pod"]["labels"]
    assert labels == {"pathcreators.io/role": "gateway-proxy"}
