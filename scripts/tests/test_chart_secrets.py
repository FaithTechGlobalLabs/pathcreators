"""Each platform pod mounts only the secrets its code reads (F-01, threat model).

The role of every key is recorded as ``pods:`` in ``config/secrets.manifest.yaml``. These
tests render the chart and check each pod against it, so a new secret can't silently reach
every pod again, and the internet-facing gateway never holds the GitHub App key or the
session and sign-in secrets.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from conftest import ENVIRONMENTS, REPO_ROOT, by_kind, render_chart

TAG = ("--set-string", "image.tag=abc123")
MANIFEST = REPO_ROOT / "config" / "secrets.manifest.yaml"
INFRA_OWNED = {"database_url", "database_migrations_url", "redis_url"}
COMPONENTS = ("api", "gateway", "worker", "migrate")
# What a file-read bug in the gateway must never expose.
NEVER_IN_GATEWAY = {
    "github_app_id",
    "github_app_private_key",
    "github_webhook_secret",
    "magic_link_secret",
    "miro_access_token",
    "session_secret",
    "smtp_password",
    "teams_database_admin_url",
    "database_migrations_url",
}


def _manifest() -> list[dict[str, Any]]:
    return yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))["secrets"]


def _app_keys_by_pod() -> dict[str, set[str]]:
    """pathcreators-app keys per pod, from the manifest's ``pods:``."""
    wanted: dict[str, set[str]] = {c: set() for c in COMPONENTS}
    for entry in _manifest():
        deployed = {"staging", "production"} & set(entry["environments"])
        if entry["name"] in INFRA_OWNED or not deployed:
            continue
        for pod in entry.get("pods", []):
            wanted[pod].add(entry["name"])
    return wanted


def _backend_pods(env: str) -> dict[str, dict[str, Any]]:
    docs = render_chart(env, *TAG)
    workloads = {**by_kind(docs, "Deployment"), **by_kind(docs, "Job")}
    pods = {}
    for name, doc in workloads.items():
        component = name.removeprefix("pathcreators-")
        if component in COMPONENTS:
            pods[component] = doc["spec"]["template"]["spec"]
    assert set(pods) == set(COMPONENTS)
    return pods


def _secret_sources(pod: dict[str, Any], secret: str) -> list[dict[str, Any]]:
    volume = next(v for v in pod["volumes"] if v["name"] == "secrets")
    return [
        s["secret"]
        for s in volume["projected"]["sources"]
        if "secret" in s and s["secret"]["name"] == secret
    ]


def _mounted(pod: dict[str, Any], secret: str) -> set[str]:
    keys: set[str] = set()
    for source in _secret_sources(pod, secret):
        # A source without items would mount every key in the Secret.
        assert source.get("items"), f"{secret} is mounted whole"
        keys |= {item["key"] for item in source["items"]}
    return keys


def test_every_secret_a_deployed_pod_can_get_records_its_pods() -> None:
    for entry in _manifest():
        deployed = {"staging", "production"} & set(entry["environments"])
        if deployed:
            assert entry.get("pods"), f"{entry['name']}: say which pods read it (`pods:`)"


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_each_pod_mounts_exactly_the_app_keys_the_manifest_gives_it(env: str) -> None:
    wanted = _app_keys_by_pod()
    for component, pod in _backend_pods(env).items():
        assert _mounted(pod, "pathcreators-app") == wanted[component], component


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_the_gateway_gets_no_github_session_sign_in_or_mail_secret(env: str) -> None:
    gateway = _backend_pods(env)["gateway"]
    mounted = set()
    for secret in ("pathcreators-app", "pathcreators-infra", "pathcreators-worker"):
        mounted |= _mounted(gateway, secret)
    assert not mounted & NEVER_IN_GATEWAY
    assert mounted == {
        "builder_token_pepper",
        "credentials_master_key",
        "credentials_master_key_previous",
        "mobbin_api_key",
        "sentry_dsn",
        "database_url",
        "redis_url",
    }


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_the_migration_job_gets_no_app_secret(env: str) -> None:
    assert _secret_sources(_backend_pods(env)["migrate"], "pathcreators-app") == []


@pytest.mark.parametrize("env", ENVIRONMENTS)
def test_generated_keys_are_required_and_the_rest_optional(env: str) -> None:
    """A required key that's missing keeps the pod from starting, so only keys every
    environment has (``local: generate``, never ``optional_in``) are required. The rest are
    mounted when present: local staging has no GitHub App or SMTP password."""
    always = {
        e["name"] for e in _manifest() if e.get("local") == "generate" and not e.get("optional_in")
    }
    for component, pod in _backend_pods(env).items():
        for source in _secret_sources(pod, "pathcreators-app"):
            keys = {item["key"] for item in source["items"]}
            if source["optional"]:
                assert not keys & always, component
            else:
                assert keys <= always, component
        if component != "migrate":
            # Each pod still needs the Secret itself: one required source.
            assert any(not s["optional"] for s in _secret_sources(pod, "pathcreators-app"))
