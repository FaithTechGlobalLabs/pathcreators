"""The platform chart: four workloads, secrets as files, migrations as a hook (E01.S2.T5/T6)."""

from __future__ import annotations

import subprocess

import pytest

from conftest import ENVIRONMENTS, by_kind, render_chart

TAG = ("--set-string", "image.tag=abc123")
DOMAINS = {
    "local-staging": "staging.pathcreators.localtest.me",
    "staging": "staging.pathcreators.faithtech.com",
    "production": "pathcreators.faithtech.com",
}


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_web_api_worker_and_gateway_are_deployed(env: str) -> None:
    deployments = by_kind(render_chart(env, *TAG), "Deployment")
    assert set(deployments) == {f"pathcreators-{c}" for c in ("web", "api", "worker", "gateway")}


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_backend_pods_mount_both_secrets_as_files_in_run_secrets(env: str) -> None:
    docs = render_chart(env, *TAG)
    pods = [d["spec"]["template"]["spec"] for d in by_kind(docs, "Deployment").values()]
    pods += [d["spec"]["template"]["spec"] for d in by_kind(docs, "Job").values()]
    backend = [p for p in pods if "pathcreators-backend" in p["containers"][0]["image"]]
    assert len(backend) == 4  # api, worker, gateway, migrate
    for pod in backend:
        volume = next(v for v in pod["volumes"] if v["name"] == "secrets")
        sources = [s["secret"]["name"] for s in volume["projected"]["sources"] if "secret" in s]
        is_worker = pod["containers"][0]["args"] == ["worker"]
        is_migrate = pod["containers"][0]["args"] == ["migrate"]
        # The worker alone also gets the teams-database credentials (E05.S3). The migration
        # Job gets no app secret; the others get their required and optional app keys
        # (F-01, test_chart_secrets.py).
        app = [] if is_migrate else ["pathcreators-app", "pathcreators-app"]
        assert sources == ["pathcreators-infra", *app] + (
            ["pathcreators-worker"] if is_worker else []
        )
        # Each key keeps its name, so /run/secrets/<name> matches .secrets/<name> locally.
        # Only the migration Job gets the schema owner's database_migrations_url; api,
        # gateway and worker get the app role's database_url and redis_url (E04.S2).
        secrets = [s["secret"] for s in volume["projected"]["sources"] if "secret" in s]
        by_name = {s["name"]: s for s in secrets}
        if is_migrate:
            assert "items" not in by_name["pathcreators-infra"]
        else:
            items = by_name["pathcreators-infra"]["items"]
            assert items == [{"key": k, "path": k} for k in ("database_url", "redis_url")]
        container = pod["containers"][0]
        mount = next(m for m in container["volumeMounts"] if m["name"] == "secrets")
        assert mount == {"name": "secrets", "mountPath": "/run/secrets", "readOnly": True}
        env_vars = {e["name"]: e.get("value") for e in container["env"]}
        assert env_vars["PATHCREATORS_SECRETS_DIR"] == "/run/secrets"
        # Service links would inject PATHCREATORS_API_PORT=tcp://… and break settings.
        assert pod["enableServiceLinks"] is False
        assert pod["securityContext"]["runAsNonRoot"] is True
        assert container["securityContext"]["readOnlyRootFilesystem"] is True


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_migrations_run_as_a_pre_install_and_pre_upgrade_hook(env: str) -> None:
    jobs = by_kind(render_chart(env, *TAG), "Job")
    job = jobs["pathcreators-migrate"]
    annotations = job["metadata"]["annotations"]
    assert annotations["helm.sh/hook"] == "pre-install,pre-upgrade"
    assert "before-hook-creation" in annotations["helm.sh/hook-delete-policy"]
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["args"] == ["migrate"]
    assert container["image"].endswith("/pathcreators-backend:abc123")


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_http_routes_attach_to_the_shared_gateway_for_the_environment_zone(env: str) -> None:
    docs = render_chart(env, *TAG)
    domain = DOMAINS[env]
    assert "Ingress" not in {d["kind"] for d in docs}
    routes = by_kind(docs, "HTTPRoute")
    app = routes["pathcreators"]
    assert app["spec"]["hostnames"] == [domain]
    assert app["spec"]["parentRefs"] == [
        {"name": "pathcreators", "namespace": "pathcreators-gateway", "sectionName": "https-apex"}
    ]
    api_rule, web_rule = app["spec"]["rules"]
    assert {m["path"]["value"] for m in api_rule["matches"]} >= {"/api", "/healthz", "/readyz"}
    assert api_rule["backendRefs"] == [{"name": "pathcreators-api", "port": 80}]
    assert web_rule["backendRefs"] == [{"name": "pathcreators-web", "port": 80}]
    gateway = routes["pathcreators-gateway"]
    assert gateway["spec"]["hostnames"] == [f"gateway.{domain}"]
    assert gateway["spec"]["parentRefs"][0]["sectionName"] == "https-services"
    assert gateway["spec"]["rules"][0]["timeouts"]["request"] == "900s"


def test_the_ai_gateway_route_accepts_32_mb_bodies() -> None:
    policy = by_kind(render_chart("staging", *TAG), "BackendTrafficPolicy")["pathcreators-gateway"]
    assert policy["spec"]["targetRefs"] == [
        {"group": "gateway.networking.k8s.io", "kind": "HTTPRoute", "name": "pathcreators-gateway"}
    ]
    assert policy["spec"]["requestBuffer"]["limit"] == "32Mi"


def test_the_ai_gateway_route_limits_each_client_address() -> None:
    """E14.S6 R-26: one address can't flood the gateway (and its database) with forged
    tokens; the limit is far above a whole venue behind one NAT."""
    policy = by_kind(render_chart("staging", *TAG), "BackendTrafficPolicy")["pathcreators-gateway"]
    rules = policy["spec"]["rateLimit"]["local"]["rules"]
    assert [r["clientSelectors"] for r in rules] == [
        [{"sourceCIDR": {"type": "Distinct", "value": cidr}}] for cidr in ("0.0.0.0/0", "::/0")
    ]
    assert {(r["limit"]["requests"], r["limit"]["unit"]) for r in rules} == {(6000, "Minute")}


@pytest.mark.parametrize(
    ("env", "cidr"), [("local-staging", "10.42.0.0/16"), ("staging", "10.244.0.0/16")]
)
def test_uvicorn_trusts_forwarded_headers_only_from_the_pod_network(env: str, cidr: str) -> None:
    for deployment in by_kind(render_chart(env, *TAG), "Deployment").values():
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        if "pathcreators-backend" not in container["image"]:
            continue
        env_vars = {e["name"]: e.get("value") for e in container["env"]}
        assert env_vars["FORWARDED_ALLOW_IPS"] == cidr


def test_only_the_gateway_proxies_reach_web_api_and_gateway() -> None:
    policies = by_kind(render_chart("staging", *TAG), "NetworkPolicy")
    deny = policies["pathcreators-default-deny"]
    assert deny["spec"]["policyTypes"] == ["Ingress"]
    assert "ingress" not in deny["spec"]
    allow = policies["pathcreators-from-gateway"]
    (rule,) = allow["spec"]["ingress"]
    assert rule["from"] == [
        {
            "namespaceSelector": {
                "matchLabels": {"kubernetes.io/metadata.name": "envoy-gateway-system"}
            },
            "podSelector": {"matchLabels": {"pathcreators.io/role": "gateway-proxy"}},
        }
    ]


def test_platform_egress_reaches_the_vpc_databases_but_no_other_private_range() -> None:
    egress = by_kind(render_chart("staging", *TAG), "NetworkPolicy")["pathcreators-egress"]
    rules = egress["spec"]["egress"]
    db = next(r for r in rules if r["to"][0].get("ipBlock", {}).get("cidr") == "10.110.0.0/20")
    assert {p["port"] for p in db["ports"]} == {25060, 25061}
    internet = next(r for r in rules if r["to"][0].get("ipBlock", {}).get("cidr") == "0.0.0.0/0")
    assert "10.0.0.0/8" in internet["to"][0]["ipBlock"]["except"]
    assert "169.254.0.0/16" in internet["to"][0]["ipBlock"]["except"]


def test_images_are_pulled_by_digest_when_given() -> None:
    digest = "sha256:" + "ab" * 32
    docs = render_chart("production", *TAG, "--set-string", f"image.digests.backend={digest}")
    images = {
        d["spec"]["template"]["spec"]["containers"][0]["image"]
        for d in by_kind(docs, "Deployment").values()
    }
    assert f"registry.digitalocean.com/pathcreators/pathcreators-backend@{digest}" in images
    with pytest.raises(subprocess.CalledProcessError):
        render_chart("production", *TAG, "--set-string", "image.digests.web=latest")


def test_gateway_keeps_at_least_two_replicas_and_a_disruption_budget() -> None:
    for env in ENVIRONMENTS:
        docs = render_chart(env, *TAG)
        assert by_kind(docs, "Deployment")["pathcreators-gateway"]["spec"]["replicas"] >= 2
        assert "pathcreators-gateway" in by_kind(docs, "PodDisruptionBudget")


def test_platform_pods_stay_off_the_teams_pool() -> None:
    for deployment in by_kind(render_chart("staging", *TAG), "Deployment").values():
        pod = deployment["spec"]["template"]["spec"]
        assert pod["nodeSelector"] == {"pathcreators.io/pool": "system"}


def test_deploy_without_an_image_tag_fails() -> None:
    with pytest.raises(subprocess.CalledProcessError) as err:
        render_chart("staging")
    assert "image.tag is required" in err.value.stderr


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_only_the_worker_has_a_service_account_token_and_the_orchestrator(env: str) -> None:
    docs = render_chart(env, *TAG)
    deployments = by_kind(docs, "Deployment")
    for name, deployment in deployments.items():
        pod = deployment["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False, name
        container = pod["containers"][0]
        env_vars = {e["name"]: e.get("value") for e in container.get("env", [])}
        projected = next(
            (v["projected"]["sources"] for v in pod.get("volumes", []) if v["name"] == "secrets"),
            [],
        )
        tokens = [s for s in projected if "serviceAccountToken" in s]
        if name.endswith("-worker"):
            assert pod["serviceAccountName"] == "pathcreators-worker"
            grace = float(env_vars["PATHCREATORS_JOBS_SHUTDOWN_GRACE_SECONDS"])
            assert pod["terminationGracePeriodSeconds"] > grace
            assert env_vars["PATHCREATORS_JOBS_HEALTH_HOST"] == "0.0.0.0"  # noqa: S104 - pod IP
            assert tokens == [
                {
                    "serviceAccountToken": {
                        "path": "kubernetes.io/serviceaccount/token",
                        "expirationSeconds": 3607,
                    }
                }
            ]
            assert env_vars["PATHCREATORS_ORCHESTRATOR_ENABLED"] == "true"
            assert env_vars["PATHCREATORS_TEAMS_DATABASE_CA_FILE"].startswith("/run/secrets/")
        else:
            assert "serviceAccountName" not in pod, name
            assert tokens == [], name
            assert "PATHCREATORS_ORCHESTRATOR_ENABLED" not in env_vars, name
        if name.endswith("-api"):
            assert env_vars["PATHCREATORS_JOBS_OUTBOX_VIA_WORKER"] == "true"
            assert env_vars["PATHCREATORS_OUTBOX_IN_PROCESS_RETRY"] == "false"
    assert "pathcreators-worker" in by_kind(docs, "ServiceAccount")
    policies = by_kind(docs, "NetworkPolicy")
    worker = policies["pathcreators-worker-egress"]["spec"]
    assert worker["podSelector"]["matchLabels"]["app.kubernetes.io/component"] == "worker"
    monitors = by_kind(docs, "ServiceMonitor")
    assert "pathcreators-worker" in monitors


GATEWAY_DRAIN_MINIMUM = 180 + 15 + 31  # drain.seconds + drain.cutoffSeconds + 31 (E14.S2)


def test_gateway_grace_period_must_exceed_the_whole_shutdown() -> None:
    """SIGTERM to exit takes up to drain + cutoff + 0.1 s + 5 s backstop + 10 s cleanup + 15 s
    lifespan: the chart refuses a grace period that the kubelet would cut short."""
    with pytest.raises(subprocess.CalledProcessError) as err:
        render_chart(
            "production",
            *TAG,
            "--set",
            f"gateway.terminationGracePeriodSeconds={GATEWAY_DRAIN_MINIMUM}",
        )
    assert "must exceed drain.seconds + drain.cutoffSeconds + 31" in err.value.stderr
    docs = render_chart(
        "production",
        *TAG,
        "--set",
        f"gateway.terminationGracePeriodSeconds={GATEWAY_DRAIN_MINIMUM + 1}",
    )
    pod = by_kind(docs, "Deployment")["pathcreators-gateway"]["spec"]["template"]["spec"]
    assert pod["terminationGracePeriodSeconds"] == GATEWAY_DRAIN_MINIMUM + 1


def test_default_grace_period_covers_the_default_drain() -> None:
    pod = by_kind(render_chart("production", *TAG), "Deployment")["pathcreators-gateway"]
    assert pod["spec"]["template"]["spec"]["terminationGracePeriodSeconds"] > GATEWAY_DRAIN_MINIMUM


@pytest.mark.parametrize("env", ["staging", "production"])
def test_a_single_gateway_replica_is_refused_where_builders_depend_on_it(env: str) -> None:
    with pytest.raises(subprocess.CalledProcessError) as err:
        render_chart(env, *TAG, "--set", "gateway.replicas=1")
    assert "gateway.replicas must be at least 2" in err.value.stderr


@pytest.mark.parametrize("key", ["seconds", "cutoffSeconds", "propagationSeconds"])
def test_fractional_drain_seconds_are_refused_not_truncated(key: str) -> None:
    with pytest.raises(subprocess.CalledProcessError) as err:
        render_chart("production", *TAG, "--set", f"gateway.drain.{key}=5.5")
    assert "must be a whole number of seconds" in err.value.stderr


def test_gateway_pdb_allows_one_pod_down_at_a_time() -> None:
    pdb = by_kind(render_chart("production", *TAG), "PodDisruptionBudget")["pathcreators-gateway"]
    assert pdb["spec"] == {
        "maxUnavailable": 1,
        "selector": pdb["spec"]["selector"],
    }
