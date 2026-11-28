from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr

from pathcreators.settings import (
    Environment,
    ModuleSettings,
    Settings,
    find_repo_root,
    get_settings,
    registered_settings_classes,
    resolve_secrets_dirs,
)


class _DemoSettings(ModuleSettings):
    demo_token: SecretStr | None = None
    demo_retries: int = 3


def test_secret_file_name_is_the_field_name(isolated_settings: Path) -> None:
    (isolated_settings / "demo_token").write_text("from-file\n")
    settings = _DemoSettings()
    assert settings.demo_token is not None
    assert settings.demo_token.get_secret_value() == "from-file"


def test_env_var_uses_prefix_and_beats_secret_file(
    isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (isolated_settings / "demo_token").write_text("from-file")
    monkeypatch.setenv("PATHCREATORS_DEMO_TOKEN", "from-env")
    monkeypatch.setenv("PATHCREATORS_DEMO_RETRIES", "7")
    settings = _DemoSettings()
    assert settings.demo_token is not None
    assert settings.demo_token.get_secret_value() == "from-env"
    assert settings.demo_retries == 7


def test_secret_values_are_not_shown_in_repr(isolated_settings: Path) -> None:
    (isolated_settings / "demo_token").write_text("do-not-print-me")
    assert "do-not-print-me" not in repr(_DemoSettings())


def test_explicit_secrets_dir_argument_wins(tmp_path: Path) -> None:
    (tmp_path / "demo_token").write_text("explicit")
    settings = _DemoSettings(_secrets_dir=tmp_path)
    assert settings.demo_token is not None
    assert settings.demo_token.get_secret_value() == "explicit"


def test_missing_secrets_dir_is_tolerated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PATHCREATORS_SECRETS_DIR")
    monkeypatch.chdir(tmp_path)  # no repo root, no .secrets
    assert _DemoSettings().demo_token is None


def test_repo_secrets_dir_found_from_a_subdirectory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PATHCREATORS_SECRETS_DIR")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "secrets.manifest.yaml").write_text("version: 1\nsecrets: []\n")
    (tmp_path / ".secrets").mkdir()
    sub = tmp_path / "backend" / "src"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert find_repo_root() == tmp_path.resolve()
    assert (tmp_path / ".secrets").resolve() in [p.resolve() for p in resolve_secrets_dirs()]


def test_get_settings_is_cached_per_class() -> None:
    assert get_settings() is get_settings(Settings)
    assert get_settings(_DemoSettings) is get_settings(_DemoSettings)
    assert get_settings().environment is Environment.TEST


def test_subclasses_are_registered() -> None:
    assert _DemoSettings in registered_settings_classes()
    assert Settings in registered_settings_classes()


def test_json_logs_default_depends_on_environment() -> None:
    assert Settings(environment=Environment.LOCAL).json_logs is False
    assert Settings(environment=Environment.PRODUCTION).json_logs is True
    assert Settings(environment=Environment.PRODUCTION, log_json=False).json_logs is False
