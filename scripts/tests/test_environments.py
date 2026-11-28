"""Environment definitions agree everywhere (E01.S2.T2): docs matrix, chart values, Terraform."""

from __future__ import annotations

import re

import pytest

from conftest import CHART, REPO_ROOT, load_yaml

DOC = REPO_ROOT / "docs" / "engineering" / "environments.md"
EXPECTED = {
    "local-staging": "staging.pathcreators.localtest.me",
    "staging": "staging.pathcreators.faithtech.com",
    "production": "pathcreators.faithtech.com",
}


@pytest.mark.parametrize(("env", "zone"), EXPECTED.items())
def test_chart_values_use_the_d13_zones(env: str, zone: str) -> None:
    values = load_yaml(CHART / f"values-{env}.yaml")
    assert values["domain"] == zone
    assert values["environmentLabel"] == env


@pytest.mark.parametrize(("env", "zone"), EXPECTED.items())
def test_the_environment_matrix_documents_each_zone(env: str, zone: str) -> None:
    text = DOC.read_text(encoding="utf-8")
    row = next((line for line in text.splitlines() if line.startswith(f"| **{env}**")), None)
    assert row is not None, f"no matrix row for {env} in {DOC.name}"
    assert f"`{zone}`" in row


def test_terraform_zones_match() -> None:
    def default_zone(path: str) -> str:
        text = (REPO_ROOT / path).read_text(encoding="utf-8")
        match = re.search(r'variable "dns_zone"[^}]*?default\s*=\s*"([^"]+)"', text, re.S)
        assert match, path
        return match.group(1)

    assert default_zone("infra/terraform/envs/staging/10-infra/variables.tf") == EXPECTED["staging"]
    assert (
        default_zone("infra/terraform/envs/production/10-infra/variables.tf")
        == EXPECTED["production"]
    )
    local = (REPO_ROOT / "infra/terraform/envs/local/variables.tf").read_text(encoding="utf-8")
    assert f'default     = "{EXPECTED["local-staging"]}"' in local


def test_local_staging_hostnames_resolve_to_loopback_without_dns_changes() -> None:
    lib = (REPO_ROOT / "scripts" / "lib" / "local-staging-env.sh").read_text(encoding="utf-8")
    assert "PC_STAGING_DOMAIN:-staging.pathcreators.localtest.me" in lib
