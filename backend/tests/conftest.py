"""Shared fixtures. Tests never read the developer's real .secrets/."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from pathcreators.settings import get_settings


@pytest.fixture(autouse=True)
def isolated_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Path]:
    """Point the secrets dir at an empty temp dir and clear cached settings around each test."""
    secrets_dir = tmp_path_factory.mktemp("secrets")
    monkeypatch.setenv("PATHCREATORS_SECRETS_DIR", str(secrets_dir))
    monkeypatch.setenv("PATHCREATORS_ENVIRONMENT", "test")
    get_settings.cache_clear()
    yield secrets_dir
    get_settings.cache_clear()
