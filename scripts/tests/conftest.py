from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CHART = REPO_ROOT / "infra" / "helm" / "pathcreators"
ENVIRONMENTS = ("local-staging", "staging", "production")


def render_chart(env: str, *extra: str) -> list[dict[str, Any]]:
    """`helm template` the platform chart for one environment; returns the documents."""
    if shutil.which("helm") is None:
        pytest.skip("helm is not installed")
    out = subprocess.run(
        [
            "helm",
            "template",
            "pathcreators",
            str(CHART),
            "--namespace",
            "pathcreators-system",
            "-f",
            str(CHART / f"values-{env}.yaml"),
            *extra,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [d for d in yaml.safe_load_all(out) if d]


def by_kind(docs: list[dict[str, Any]], kind: str) -> dict[str, dict[str, Any]]:
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == kind}


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))
