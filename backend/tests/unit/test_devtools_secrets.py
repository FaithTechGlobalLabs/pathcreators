from __future__ import annotations

import stat
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from pathcreators.devtools import secrets as tool
from pathcreators.settings import find_repo_root

REPO_ROOT = find_repo_root(Path(__file__).parent)
assert REPO_ROOT is not None
MANIFEST_PATH = REPO_ROOT / "config" / "secrets.manifest.yaml"

PLAN_NAMES = {
    # implementation-plan §6.2
    "database_url",
    "redis_url",
    "session_secret",
    "credentials_master_key",
    "builder_token_pepper",
    "magic_link_secret",
    "anthropic_api_key",
    "mobbin_api_key",
    "github_app_id",
    "github_app_private_key",
    "github_webhook_secret",
    "digitalocean_token",
    "miro_access_token",
    "smtp_password",
    "kubeconfig_staging",
}


@pytest.fixture
def manifest() -> tool.Manifest:
    return tool.load_manifest(MANIFEST_PATH)


def test_repo_manifest_lists_every_planned_secret(manifest: tool.Manifest) -> None:
    assert manifest.names >= PLAN_NAMES


def test_no_pathfinder_oidc_secrets(manifest: tool.Manifest) -> None:
    # ADR-010: PathCreators has its own accounts (email magic link), not Pathfinder OIDC.
    assert not {n for n in manifest.names if "oidc" in n or n.startswith("pathfinder_")}


def test_magic_link_secret_is_generated_locally(manifest: tool.Manifest, tmp_path: Path) -> None:
    # E04.S1 uses it: required everywhere, and `just init-secrets` creates a dev value.
    assert tool.check(manifest, tmp_path).findings  # sanity: the folder starts empty
    tool.init(manifest, tmp_path)
    statuses = {f.name: f.status for f in tool.check(manifest, tmp_path).findings}
    assert statuses["magic_link_secret"] is tool.Status.OK
    assert len((tmp_path / "magic_link_secret").read_text().strip()) >= 32


def test_repo_manifest_holds_no_values() -> None:
    raw = yaml.safe_load(MANIFEST_PATH.read_text())
    allowed = {"name", "purpose", "environments", "owner", "local", "optional_in", "pods"}
    for entry in raw["secrets"]:
        assert set(entry) <= allowed, entry["name"]


def test_every_generated_secret_has_a_generator(manifest: tool.Manifest) -> None:
    generated = {s.name for s in manifest.secrets if s.local is tool.LocalMode.GENERATE}
    assert generated <= set(tool.GENERATORS)


def test_check_reports_missing_required_and_optional(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    report = tool.check(manifest, tmp_path / "absent")
    statuses = {f.name: f.status for f in report.findings}
    assert statuses["database_url"] is tool.Status.MISSING
    assert statuses["anthropic_api_key"] is tool.Status.OPTIONAL_MISSING
    assert "smtp_password" not in statuses  # not needed locally
    assert not report.ok
    text = tool.format_report(report)
    assert "MISSING   database_url" in text
    assert "just init-secrets" in text


def test_init_then_check_passes_locally(manifest: tool.Manifest, tmp_path: Path) -> None:
    secrets_dir = tmp_path / ".secrets"
    result = tool.init(manifest, secrets_dir)
    assert "database_url" in result.created
    assert result.kept == []
    assert result.updated == []
    report = tool.check(manifest, secrets_dir)
    assert report.ok, tool.format_report(report)
    assert stat.S_IMODE(secrets_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE((secrets_dir / "session_secret").stat().st_mode) == 0o600
    password = (secrets_dir / "postgres_password").read_text().strip()
    assert password in (secrets_dir / "database_migrations_url").read_text()


def test_init_never_overwrites(manifest: tool.Manifest, tmp_path: Path) -> None:
    secrets_dir = tmp_path / ".secrets"
    secrets_dir.mkdir()
    (secrets_dir / "session_secret").write_text("keep-me\n")
    result = tool.init(manifest, secrets_dir)
    assert "session_secret" in result.kept
    assert "session_secret" not in result.created
    assert (secrets_dir / "session_secret").read_text() == "keep-me\n"
    again = tool.init(manifest, secrets_dir)
    assert again.created == []
    assert again.updated == []


def test_check_flags_empty_and_unknown_files(manifest: tool.Manifest, tmp_path: Path) -> None:
    tool.init(manifest, tmp_path)
    (tmp_path / "redis_url").write_text("  \n")
    (tmp_path / "stray_token").write_text("x")
    statuses = {f.name: f.status for f in tool.check(manifest, tmp_path).findings}
    assert statuses["redis_url"] is tool.Status.EMPTY
    assert statuses["stray_token"] is tool.Status.UNKNOWN
    assert "README.md" not in statuses


def test_report_never_contains_values(manifest: tool.Manifest, tmp_path: Path) -> None:
    tool.init(manifest, tmp_path)
    text = tool.format_report(tool.check(manifest, tmp_path))
    for path in tmp_path.iterdir():
        if path.name != "README.md":
            assert path.read_text().strip() not in text


def test_check_for_staging_requires_cluster_secrets(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    statuses = {f.name: f.status for f in tool.check(manifest, tmp_path, "staging").findings}
    assert statuses["smtp_password"] is tool.Status.MISSING
    assert "anthropic_api_key" not in statuses


def test_cli_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--manifest", str(MANIFEST_PATH), "--dir", str(tmp_path / "s")]
    assert tool.main([*args, "check"]) == 1
    assert tool.main([*args, "init"]) == 0
    assert tool.main([*args, "check"]) == 0
    out = capsys.readouterr().out
    assert "All required secrets are present." in out


@pytest.mark.parametrize(
    "bad",
    [
        {
            "version": 1,
            "secrets": [{"name": "a", "purpose": "p", "environments": ["local"], "owner": "o"}],
        },
        {
            "version": 1,
            "secrets": [
                {
                    "name": "a",
                    "purpose": "p",
                    "environments": ["staging"],
                    "owner": "o",
                    "local": "generate",
                }
            ],
        },
        {
            "version": 1,
            "secrets": [
                {"name": "Bad-Name", "purpose": "p", "environments": ["staging"], "owner": "o"}
            ],
        },
        {
            "version": 1,
            "secrets": [
                {
                    "name": "a",
                    "purpose": "p",
                    "environments": ["staging"],
                    "owner": "o",
                    "value": "x",
                }
            ],
        },
        {"version": 2, "secrets": []},
    ],
)
def test_manifest_validation_rejects_bad_entries(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        tool.Manifest.model_validate(bad)


def test_manifest_rejects_duplicates() -> None:
    entry = {"name": "a", "purpose": "p", "environments": ["staging"], "owner": "o"}
    with pytest.raises(ValidationError, match="duplicate"):
        tool.Manifest.model_validate({"version": 1, "secrets": [entry, entry]})


# --- init: ports and the postgres password ------------------------------------------


@pytest.fixture
def default_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PC_POSTGRES_PORT", raising=False)
    monkeypatch.delenv("PC_REDIS_PORT", raising=False)


def _snapshot(secrets_dir: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in secrets_dir.iterdir()}


@pytest.mark.usefixtures("default_ports")
def test_init_follows_a_port_change_without_touching_passwords(
    manifest: tool.Manifest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool.init(manifest, tmp_path)
    before = _snapshot(tmp_path)
    assert ":58432/" in before["database_url"]
    assert ":58432/" in before["database_migrations_url"]
    assert ":58379/" in before["redis_url"]

    monkeypatch.setenv("PC_POSTGRES_PORT", "59432")
    monkeypatch.setenv("PC_REDIS_PORT", "59379")
    result = tool.init(manifest, tmp_path)

    assert sorted(result.updated) == ["database_migrations_url", "database_url", "redis_url"]
    assert result.created == []
    after = _snapshot(tmp_path)
    assert ":59432/" in after["database_url"]
    assert ":59432/" in after["database_migrations_url"]
    assert before["postgres_password"].strip() in after["database_migrations_url"]
    # The app keeps its own role and password; only the port moved.
    assert after["database_url"].replace(":59432/", ":58432/") == before["database_url"]
    assert after["redis_url"].strip() == "redis://127.0.0.1:59379/0"
    for name in set(before) - {"database_url", "database_migrations_url", "redis_url"}:
        assert after[name] == before[name], f"{name} must never be rewritten"
    assert stat.S_IMODE((tmp_path / "database_url").stat().st_mode) == 0o600

    # Back to the defaults: rewritten again, then stable.
    monkeypatch.delenv("PC_POSTGRES_PORT")
    monkeypatch.delenv("PC_REDIS_PORT")
    assert sorted(tool.init(manifest, tmp_path).updated) == [
        "database_migrations_url",
        "database_url",
        "redis_url",
    ]
    assert tool.init(manifest, tmp_path).updated == []
    assert _snapshot(tmp_path) == before


@pytest.mark.usefixtures("default_ports")
def test_init_leaves_custom_urls_alone(
    manifest: tool.Manifest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool.init(manifest, tmp_path)
    custom_db = "postgresql+asyncpg://me:<pw>@db.example.invalid:5432/other\n"
    custom_redis = "redis://cache.example.invalid:6379/2\n"
    (tmp_path / "database_url").write_text(custom_db)
    (tmp_path / "redis_url").write_text(custom_redis)
    monkeypatch.setenv("PC_POSTGRES_PORT", "59432")
    monkeypatch.setenv("PC_REDIS_PORT", "59379")
    assert tool.init(manifest, tmp_path).updated == ["database_migrations_url"]
    assert (tmp_path / "database_url").read_text() == custom_db
    assert (tmp_path / "redis_url").read_text() == custom_redis


@pytest.mark.usefixtures("default_ports")
def test_init_recovers_a_missing_postgres_password_from_database_url(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    tool.init(manifest, tmp_path)
    password = (tmp_path / "postgres_password").read_text()
    url = (tmp_path / "database_migrations_url").read_text()
    (tmp_path / "postgres_password").unlink()

    result = tool.init(manifest, tmp_path)

    assert result.created == ["postgres_password"]
    assert result.updated == []
    assert (tmp_path / "postgres_password").read_text() == password
    assert (tmp_path / "database_migrations_url").read_text() == url


@pytest.mark.usefixtures("default_ports")
def test_init_rewrites_database_url_when_the_password_was_changed(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    tool.init(manifest, tmp_path)
    (tmp_path / "postgres_password").write_text("rotated-dev-value\n")
    result = tool.init(manifest, tmp_path)
    assert result.updated == ["database_migrations_url"]
    assert "pathcreators:rotated-dev-value@" in (tmp_path / "database_migrations_url").read_text()
    assert "rotated-dev-value" not in (tmp_path / "database_url").read_text()
    assert (tmp_path / "postgres_password").read_text() == "rotated-dev-value\n"


@pytest.mark.usefixtures("default_ports")
def test_init_refuses_a_missing_password_with_a_custom_database_url(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    tmp_path.joinpath("database_migrations_url").write_text(
        "postgresql+asyncpg://me:<pw>@elsewhere/db\n"
    )
    with pytest.raises(tool.SecretsInconsistent, match="postgres_password is missing"):
        tool.init(manifest, tmp_path)
    assert not (tmp_path / "postgres_password").exists()


def test_init_cli_never_prints_values(
    manifest: tool.Manifest,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = ["--manifest", str(MANIFEST_PATH), "--dir", str(tmp_path)]
    monkeypatch.setenv("PC_POSTGRES_PORT", "58432")
    assert tool.main([*args, "init"]) == 0
    monkeypatch.setenv("PC_POSTGRES_PORT", "59432")
    assert tool.main([*args, "init"]) == 0
    out = capsys.readouterr().out
    assert "updated  database_url" in out
    for path in tmp_path.iterdir():
        if path.name != "README.md":
            assert path.read_text().strip() not in out


@pytest.mark.usefixtures("default_ports")
def test_the_app_and_migrations_use_different_database_users(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    tool.init(manifest, tmp_path)
    app = (tmp_path / "database_url").read_text()
    owner = (tmp_path / "database_migrations_url").read_text()
    password = (tmp_path / "postgres_password").read_text().strip()
    assert app.startswith("postgresql+asyncpg://pathcreators_app:")
    assert owner.startswith(f"postgresql+asyncpg://pathcreators:{password}@")
    assert password not in app


@pytest.mark.usefixtures("default_ports")
def test_a_database_url_from_before_the_split_moves_to_the_app_role(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    tool.init(manifest, tmp_path)
    owner = (tmp_path / "database_migrations_url").read_text()
    (tmp_path / "database_url").write_text(owner)  # the old layout: the app used the owner
    result = tool.init(manifest, tmp_path)
    assert result.updated == ["database_url"]
    assert (
        (tmp_path / "database_url").read_text().startswith("postgresql+asyncpg://pathcreators_app:")
    )
    assert (tmp_path / "database_migrations_url").read_text() == owner


@pytest.mark.usefixtures("default_ports")
def test_an_old_checkout_recovers_the_owner_password_from_database_url(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    tool.init(manifest, tmp_path)
    owner = (tmp_path / "database_migrations_url").read_text()
    password = (tmp_path / "postgres_password").read_text()
    for name in ("postgres_password", "database_migrations_url"):
        (tmp_path / name).unlink()
    (tmp_path / "database_url").write_text(owner)
    tool.init(manifest, tmp_path)
    assert (tmp_path / "postgres_password").read_text() == password
    assert (tmp_path / "database_migrations_url").read_text() == owner


# --- optional_in: secrets that exist only some of the time (key rotation) -----------------


def test_previous_master_key_is_optional_in_deployed_environments(
    manifest: tool.Manifest, tmp_path: Path
) -> None:
    spec = next(s for s in manifest.secrets if s.name == "credentials_master_key_previous")
    assert spec.environments == ["local", "staging", "production"]
    for env in ("local", "staging", "production"):
        assert not spec.required_in(env)
    statuses = {f.name: f.status for f in tool.check(manifest, tmp_path, "staging").findings}
    assert statuses["credentials_master_key_previous"] is tool.Status.OPTIONAL_MISSING


@pytest.mark.parametrize(
    "optional_in", [["local"], ["production"]]
)  # local uses `local: optional`; must be one of its environments
def test_optional_in_is_validated(optional_in: list[str]) -> None:
    entry = {
        "name": "a",
        "purpose": "p",
        "environments": ["staging"],
        "owner": "o",
        "optional_in": optional_in,
    }
    with pytest.raises(ValidationError):
        tool.Manifest.model_validate({"version": 1, "secrets": [entry]})


def test_k8s_secrets_strict_ignores_optional_entries(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    assert REPO_ROOT is not None
    spec = importlib.util.spec_from_file_location(
        "k8s_secrets", REPO_ROOT / "scripts" / "k8s_secrets.py"
    )
    assert spec is not None
    assert spec.loader is not None
    k8s = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(k8s)
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "secrets": [
                    {"name": "needed", "purpose": "p", "environments": ["staging"], "owner": "o"},
                    {
                        "name": "rotating",
                        "purpose": "p",
                        "environments": ["staging"],
                        "owner": "o",
                        "optional_in": ["staging"],
                    },
                ],
            }
        )
    )
    source = tmp_path / "s"
    source.mkdir()
    (source / "needed").write_text("x" * 12)
    args = [
        "--env",
        "staging",
        "--from",
        str(source),
        "--namespace",
        "ns",
        "--manifest",
        str(manifest),
    ]
    assert k8s.main([*args, "--strict"]) == 0  # the optional one may be absent
    (source / "rotating").write_text("y" * 12)
    assert k8s.main([*args, "--strict"]) == 0
    assert '"rotating"' in capsys.readouterr().out  # included when present
    (source / "needed").unlink()
    assert k8s.main([*args, "--strict"]) == 1
