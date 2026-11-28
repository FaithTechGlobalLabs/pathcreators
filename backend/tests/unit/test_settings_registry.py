"""Guards for per-module settings classes (the settings extension point).

Every module may declare its own ``ModuleSettings`` subclass. Because field names double
as secret file names and env var names, they must be unique across modules, and every
secret field must be listed in config/secrets.manifest.yaml.
"""

from __future__ import annotations

import importlib
import typing
from pathlib import Path

from pydantic import SecretStr

import pathcreators
from pathcreators.devtools.secrets import load_manifest
from pathcreators.discovery import walk_modules
from pathcreators.settings import ModuleSettings, find_repo_root, registered_settings_classes


def _import_everything() -> None:
    # walk_modules raises MissingInitError rather than skipping a folder without __init__.py.
    for name in walk_modules(pathcreators):
        importlib.import_module(name)


def _app_settings_classes() -> list[type[ModuleSettings]]:
    _import_everything()
    return [c for c in registered_settings_classes() if c.__module__.startswith("pathcreators.")]


def _is_secret(annotation: object) -> bool:
    return annotation is SecretStr or SecretStr in typing.get_args(annotation)


def test_core_and_db_settings_are_registered() -> None:
    names = {c.__qualname__ for c in _app_settings_classes()}
    assert {"Settings", "DatabaseSettings"} <= names


def test_field_names_are_unique_across_modules() -> None:
    owners: dict[str, str] = {}
    clashes: list[str] = []
    for cls in _app_settings_classes():
        for field in cls.model_fields:
            owner = f"{cls.__module__}.{cls.__qualname__}"
            if field in owners and owners[field] != owner:
                clashes.append(f"{field}: {owners[field]} and {owner}")
            owners.setdefault(field, owner)
    assert clashes == [], "prefix settings fields with your module name"


def test_every_secret_field_is_in_the_manifest() -> None:
    root = find_repo_root(Path(__file__).parent)
    assert root is not None
    manifest = load_manifest(root / "config" / "secrets.manifest.yaml")
    missing = [
        f"{cls.__qualname__}.{name}"
        for cls in _app_settings_classes()
        for name, info in cls.model_fields.items()
        if _is_secret(info.annotation) and name not in manifest.names
    ]
    assert missing == [], "add these secrets to config/secrets.manifest.yaml"
