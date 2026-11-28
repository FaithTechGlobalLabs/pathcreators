"""Discovery must fail loudly on a folder without ``__init__.py``, never skip it."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest

import pathcreators
from pathcreators.api import discover_routers
from pathcreators.discovery import (
    MissingInitError,
    ensure_packages,
    folders_missing_init,
    walk_modules,
)

MakePackage = Callable[[str, dict[str, str]], ModuleType]

ZONE_PARENTS = ("domain", "security", "integrations", "gateway", "orchestrator", "jobs")


@pytest.fixture
def make_package(tmp_path: Path) -> Iterator[MakePackage]:
    """Build a throwaway top-level package from {relative path: source} and import it."""
    created: list[str] = []

    def build(name: str, files: dict[str, str]) -> ModuleType:
        root = tmp_path / name
        for rel, source in {"__init__.py": "", **files}.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
        created.append(name)
        importlib.invalidate_caches()
        return importlib.import_module(name)

    sys.path.insert(0, str(tmp_path))
    yield build
    sys.path.remove(str(tmp_path))
    for name in list(sys.modules):
        if name.split(".")[0] in created:
            del sys.modules[name]


def test_the_real_tree_has_no_folder_without_init() -> None:
    assert folders_missing_init(pathcreators) == []


@pytest.mark.parametrize("parent", ZONE_PARENTS)
def test_zone_parent_packages_exist(parent: str) -> None:
    root = Path(pathcreators.__file__).parent
    assert (root / parent / "__init__.py").is_file()
    assert f"pathcreators.{parent}" in walk_modules(pathcreators)


def test_alembic_scripts_are_not_treated_as_packages() -> None:
    names = walk_modules(pathcreators)
    assert not [n for n in names if n.startswith("pathcreators.db.migrations")]


def test_missing_init_is_reported_not_skipped(make_package: MakePackage) -> None:
    pkg = make_package(
        "pc_disc_a",
        {
            "ok/__init__.py": "",
            "ok/models.py": "",
            "domain/events/__init__.py": "",  # domain/ itself has no __init__.py
            "domain/events/models.py": "",
            "loose/models.py": "",  # no __init__.py at all
            "empty_dir/README.md": "no python here, so no __init__.py needed",
        },
    )
    assert folders_missing_init(pkg, skip=()) == ["pc_disc_a.domain", "pc_disc_a.loose"]
    with pytest.raises(MissingInitError, match=r"domain/__init__\.py.*loose/__init__\.py"):
        walk_modules(pkg, skip=())


def test_skip_prunes_a_subtree(make_package: MakePackage) -> None:
    pkg = make_package("pc_disc_b", {"scripts/env.py": "", "scripts/versions/v1.py": ""})
    ensure_packages(pkg, skip=("pc_disc_b.scripts",))
    assert walk_modules(pkg, skip=("pc_disc_b.scripts",)) == []


def test_walk_finds_nested_modules(make_package: MakePackage) -> None:
    pkg = make_package(
        "pc_disc_c",
        {"domain/__init__.py": "", "domain/teams/__init__.py": "", "domain/teams/models.py": ""},
    )
    assert "pc_disc_c.domain.teams.models" in walk_modules(pkg, skip=())


def test_router_folder_without_init_fails_start_up(make_package: MakePackage) -> None:
    pkg = make_package("pc_disc_d", {"events/routes.py": "router = None"})
    with pytest.raises(MissingInitError, match=r"events/__init__\.py"):
        discover_routers(pkg)
