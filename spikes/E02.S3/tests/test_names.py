"""Team names are collision-free: the slug pairs that concatenate alike get different names."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

NAMES = Path(__file__).resolve().parent.parent / "cluster" / "names.sh"


def names(event: str, team: str) -> dict[str, str]:
    script = (
        f'. "{NAMES}"; team_names "$1" "$2" && '
        'printf "%s %s %s %s" "$TEAM_KEY" "$TEAM_NS" "$TEAM_DB" "$TEAM_REPO"'
    )
    out = subprocess.run(
        ["bash", "-c", script, "x", event, team], capture_output=True, text=True, check=True
    )
    key, ns, db, repo = out.stdout.split()
    return {"key": key, "ns": ns, "db": db, "repo": repo}


def test_x_lumen_case_does_not_collide() -> None:
    a, b = names("bn1", "x-lumen"), names("bn1-x", "lumen")
    for field in ("ns", "db", "repo"):
        assert a[field] != b[field], field


def test_names_are_stable_and_within_limits() -> None:
    assert names("bn1", "lumen") == names("bn1", "lumen")
    n = names("a" * 20, "b" * 20)
    assert len(n["ns"]) <= 63
    assert len(n["db"].encode()) <= 63


@pytest.mark.parametrize("bad", ["Lumen", "-lumen", "lu/men", "a" * 21])
def test_invalid_slugs_are_refused(bad: str) -> None:
    script = f'. "{NAMES}"; team_names bn1 "$1"'
    assert (
        subprocess.run(
            ["bash", "-c", script, "x", bad], capture_output=True, check=False
        ).returncode
        != 0
    )
