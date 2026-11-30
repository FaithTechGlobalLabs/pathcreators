"""Check and initialise the local secrets folder against ``config/secrets.manifest.yaml``.

    python -m pathcreators.devtools.secrets check [--env local] [--dir .secrets]
    python -m pathcreators.devtools.secrets init  [--dir .secrets]

``check`` reports, by **name only**, which secrets are present, missing, empty or not in the
manifest, and exits non-zero when a required secret is missing or empty.

``init`` writes dev-only values for manifest entries marked ``local: generate`` that do not
exist yet. It never overwrites a password or key and never prints a value. The one thing it
rewrites is a *generated* local URL (``database_migrations_url``, ``database_url``,
``redis_url``) whose port no longer matches ``PC_POSTGRES_PORT`` / ``PC_REDIS_PORT`` (or, for
the owner URL, whose password no longer matches ``postgres_password``), so moving the stack to
another port just works.

Locally there are two database users: ``pathcreators`` owns the schema (compose creates it
with ``postgres_password``; migrations use ``database_migrations_url``), and
``pathcreators_app`` is the app's least-privilege role (``database_url``, with its own random
password; the first migration creates it). A ``database_url`` from before the split, which
pointed at the owner, is rewritten to the app role.

Both are wrapped by ``just check-secrets`` and ``just init-secrets``.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import secrets
import stat
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from pathcreators.settings import MANIFEST_RELATIVE_PATH, find_repo_root

EnvironmentName = Literal["local", "staging", "production"]
IGNORED_FILES = frozenset({"README.md", ".gitkeep"})


class LocalMode(StrEnum):
    GENERATE = "generate"
    MANUAL = "manual"
    OPTIONAL = "optional"


class SecretSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    purpose: str = Field(min_length=1)
    environments: list[EnvironmentName] = Field(min_length=1)
    owner: str = Field(min_length=1)
    local: LocalMode | None = None
    optional_in: list[EnvironmentName] = Field(default_factory=list)
    """Deployed environments where the secret is used when present but may be absent (e.g. a
    previous key kept only during a rotation). ``check`` and ``k8s_secrets --strict`` don't
    fail on it there."""
    pods: list[Literal["api", "gateway", "worker", "migrate"]] = Field(default_factory=list)
    """The platform pods whose code reads it. The chart mounts the key into these only
    (F-01); a test checks ``infra/helm/pathcreators/values.yaml`` against it."""

    def required_in(self, environment: str) -> bool:
        if environment not in self.environments or environment in self.optional_in:
            return False
        return not (environment == "local" and self.local is LocalMode.OPTIONAL)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1]
    secrets: list[SecretSpec]

    @field_validator("secrets")
    @classmethod
    def _unique_names(cls, value: list[SecretSpec]) -> list[SecretSpec]:
        names = [s.name for s in value]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"duplicate secret names: {', '.join(duplicates)}")
        for spec in value:
            if "local" in spec.environments and spec.local is None:
                raise ValueError(f"{spec.name}: set `local:` (generate, manual or optional)")
            if "local" not in spec.environments and spec.local is not None:
                raise ValueError(f"{spec.name}: `local:` is set but local is not an environment")
            if "local" in spec.optional_in:
                raise ValueError(f"{spec.name}: use `local: optional`, not optional_in, for local")
            if not set(spec.optional_in) <= set(spec.environments):
                raise ValueError(f"{spec.name}: optional_in must be among its environments")
        return value

    @property
    def names(self) -> set[str]:
        return {s.name for s in self.secrets}


def load_manifest(path: Path) -> Manifest:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Manifest.model_validate(data)


def default_manifest_path() -> Path:
    root = find_repo_root()
    if root is None:
        raise SystemExit(f"Could not find {MANIFEST_RELATIVE_PATH} above {Path.cwd()}")
    return root / MANIFEST_RELATIVE_PATH


# --- check --------------------------------------------------------------------------


class Status(StrEnum):
    OK = "ok"
    MISSING = "missing"
    EMPTY = "empty"
    OPTIONAL_MISSING = "optional"
    UNKNOWN = "unknown"


@dataclass
class Finding:
    name: str
    status: Status
    hint: str = ""


@dataclass
class Report:
    environment: str
    secrets_dir: Path
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.status in (Status.MISSING, Status.EMPTY)]

    @property
    def ok(self) -> bool:
        return not self.errors


def _how_to_get(spec: SecretSpec) -> str:
    if spec.local is LocalMode.GENERATE:
        return "run `just init-secrets` to create a dev-only value"
    return f"ask the owner ({spec.owner}) and save it as .secrets/{spec.name}"


def check(manifest: Manifest, secrets_dir: Path, environment: str = "local") -> Report:
    report = Report(environment=environment, secrets_dir=secrets_dir)
    present: dict[str, Path] = {}
    if secrets_dir.is_dir():
        present = {
            p.name: p for p in secrets_dir.iterdir() if p.is_file() and p.name not in IGNORED_FILES
        }
        mode = stat.S_IMODE(secrets_dir.stat().st_mode)
        if os.name == "posix" and mode & 0o077:
            report.warnings.append(
                f"{secrets_dir} is readable by other users (mode {mode:o}); "
                f"run: chmod 700 {secrets_dir}"
            )

    for spec in manifest.secrets:
        if environment not in spec.environments:
            continue
        path = present.get(spec.name)
        if path is None:
            if spec.required_in(environment):
                report.findings.append(Finding(spec.name, Status.MISSING, _how_to_get(spec)))
            else:
                report.findings.append(
                    Finding(spec.name, Status.OPTIONAL_MISSING, f"optional here: {spec.purpose}")
                )
            continue
        if not path.read_text(encoding="utf-8").strip():
            report.findings.append(Finding(spec.name, Status.EMPTY, _how_to_get(spec)))
            continue
        report.findings.append(Finding(spec.name, Status.OK))
        mode = stat.S_IMODE(path.stat().st_mode)
        if os.name == "posix" and mode & 0o077:
            report.warnings.append(f"{spec.name} is readable by other users; run: chmod 600 {path}")

    for name in sorted(set(present) - manifest.names):
        report.findings.append(
            Finding(
                name, Status.UNKNOWN, "not in config/secrets.manifest.yaml; add it or delete it"
            )
        )
    return report


_LABELS = {
    Status.OK: "ok      ",
    Status.MISSING: "MISSING ",
    Status.EMPTY: "EMPTY   ",
    Status.OPTIONAL_MISSING: "optional",
    Status.UNKNOWN: "unknown ",
}


def format_report(report: Report) -> str:
    lines = [f"Secrets for '{report.environment}' in {report.secrets_dir}"]
    if not report.secrets_dir.is_dir():
        lines.append(f"  {report.secrets_dir} does not exist yet.")
    for finding in report.findings:
        hint = f"  ({finding.hint})" if finding.hint and finding.status is not Status.OK else ""
        lines.append(f"  {_LABELS[finding.status]}  {finding.name}{hint}")
    lines.extend(f"  warning   {w}" for w in report.warnings)
    if report.ok:
        lines.append("All required secrets are present.")
    else:
        names = ", ".join(f.name for f in report.errors)
        lines.append(f"{len(report.errors)} required secret(s) missing or empty: {names}")
    return "\n".join(lines)


# --- init ---------------------------------------------------------------------------


def _token(nbytes: int) -> Callable[[dict[str, str]], str]:
    return lambda _existing: secrets.token_urlsafe(nbytes)


def _master_key(_existing: dict[str, str]) -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


DEFAULT_POSTGRES_PORT = "58432"
DEFAULT_REDIS_PORT = "58379"

# The exact shapes `init` generates. Only URLs of this shape are ever rewritten; a URL the
# developer pointed somewhere else (another host, user or database) is left alone.
_LOCAL_DATABASE_URL = re.compile(
    r"^postgresql\+asyncpg://pathcreators:(?P<password>[^@/\s]+)@127\.0\.0\.1:(?P<port>\d+)/pathcreators$"
)
"""The schema owner's local URL (``database_migrations_url``; ``database_url`` before the split)."""
_LOCAL_APP_DATABASE_URL = re.compile(
    r"^postgresql\+asyncpg://pathcreators_app:(?P<password>[^@/\s]+)@127\.0\.0\.1:(?P<port>\d+)/pathcreators$"
)
LOCAL_APP_ROLE = "pathcreators_app"
_LOCAL_REDIS_URL = re.compile(r"^redis://127\.0\.0\.1:(?P<port>\d+)/0$")


def _postgres_port() -> str:
    return os.environ.get("PC_POSTGRES_PORT") or DEFAULT_POSTGRES_PORT


def _redis_port() -> str:
    return os.environ.get("PC_REDIS_PORT") or DEFAULT_REDIS_PORT


def _local_database_url(password: str, port: str, user: str = "pathcreators") -> str:
    return f"postgresql+asyncpg://{user}:{password}@127.0.0.1:{port}/pathcreators"


def _local_redis_url(port: str) -> str:
    return f"redis://127.0.0.1:{port}/0"


def _database_migrations_url(existing: dict[str, str]) -> str:
    return _local_database_url(existing["postgres_password"], _postgres_port())


def _database_url(_existing: dict[str, str]) -> str:
    """The app's own role, with its own password (token_urlsafe: no URL-special characters)."""
    return _local_database_url(secrets.token_urlsafe(24), _postgres_port(), LOCAL_APP_ROLE)


def _redis_url(_existing: dict[str, str]) -> str:
    return _local_redis_url(_redis_port())


# Order matters: database_migrations_url is built from postgres_password.
GENERATORS: dict[str, Callable[[dict[str, str]], str]] = {
    "postgres_password": _token(24),
    "database_migrations_url": _database_migrations_url,
    "database_url": _database_url,
    "redis_url": _redis_url,
    "session_secret": _token(48),
    "credentials_master_key": _master_key,
    "builder_token_pepper": _token(32),
    "magic_link_secret": _token(48),
}

SECRETS_README = """\
# .secrets/ (git-ignored)

One secret per file; the file name is the setting name. The list of names, what each
is for and who owns it is in config/secrets.manifest.yaml.

  just init-secrets    create dev-only values for the local stack
  just check-secrets   see what is missing

Never commit, paste or log these values.
"""


class SecretsInconsistent(SystemExit):
    """``.secrets/`` is in a state ``init`` cannot repair without guessing."""


@dataclass
class InitResult:
    created: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    """Generated local URLs rewritten for a new port or password (never passwords)."""


def _read(path: Path) -> str | None:
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8").strip() or None


def _write_secret(path: Path, value: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value + "\n")
    os.chmod(path, 0o600)


def _recover_postgres_password(secrets_dir: Path, result: InitResult) -> None:
    """If postgres_password is gone but the owner URL survives, take the password back from it.

    Generating a fresh password instead would silently break the stack: the Postgres volume
    and database_url both still use the old one.
    """
    if _read(secrets_dir / "postgres_password") is not None:
        return
    name = "database_migrations_url"
    url = _read(secrets_dir / name)
    if url is None:  # from before the owner/app split, database_url was the owner's URL
        name, url = "database_url", _read(secrets_dir / "database_url")
    if url is None:
        return
    match = _LOCAL_DATABASE_URL.match(url)
    if match is None:
        if _LOCAL_APP_DATABASE_URL.match(url):
            return  # the app's URL holds the app's password, not the owner's
        raise SecretsInconsistent(
            f"postgres_password is missing but {name} exists and is not a local-stack URL, "
            "so the two cannot be matched up. Either restore .secrets/postgres_password, or "
            f"delete .secrets/{name} too and run `just reset && just up` (wipes the local "
            "database) to regenerate both."
        )
    _write_secret(secrets_dir / "postgres_password", match["password"])
    result.created.append("postgres_password")


def _sync_local_urls(secrets_dir: Path, result: InitResult) -> None:
    """Rewrite generated local URLs whose port (or embedded password) is out of date."""
    owner_path = secrets_dir / "database_migrations_url"
    url = _read(owner_path)
    password = _read(secrets_dir / "postgres_password")
    match = _LOCAL_DATABASE_URL.match(url) if url else None
    if match and password and (match["port"], match["password"]) != (_postgres_port(), password):
        # postgres_password is the source of truth: docker compose creates the database with it.
        _write_secret(owner_path, _local_database_url(password, _postgres_port()))
        result.updated.append("database_migrations_url")

    app_path = secrets_dir / "database_url"
    url = _read(app_path)
    if url and _LOCAL_DATABASE_URL.match(url):
        # From before the owner/app split: point the app at its own role from now on.
        _write_secret(app_path, _database_url({}))
        result.updated.append("database_url")
    elif url and (app := _LOCAL_APP_DATABASE_URL.match(url)) and app["port"] != _postgres_port():
        _write_secret(
            app_path, _local_database_url(app["password"], _postgres_port(), LOCAL_APP_ROLE)
        )
        result.updated.append("database_url")

    redis_path = secrets_dir / "redis_url"
    url = _read(redis_path)
    match = _LOCAL_REDIS_URL.match(url) if url else None
    if match and match["port"] != _redis_port():
        _write_secret(redis_path, _local_redis_url(_redis_port()))
        result.updated.append("redis_url")


def init(manifest: Manifest, secrets_dir: Path) -> InitResult:
    """Create missing ``local: generate`` secrets and re-point generated local URLs."""
    wanted = [s.name for s in manifest.secrets if s.local is LocalMode.GENERATE]
    unknown = [n for n in wanted if n not in GENERATORS]
    if unknown:
        raise SystemExit(
            "No dev-value generator for: "
            + ", ".join(unknown)
            + " (add one to GENERATORS in pathcreators/devtools/secrets.py)"
        )

    secrets_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(secrets_dir, 0o700)
    readme = secrets_dir / "README.md"
    if not readme.exists():
        readme.write_text(SECRETS_README, encoding="utf-8")

    result = InitResult()
    if "postgres_password" in wanted:
        _recover_postgres_password(secrets_dir, result)

    existing: dict[str, str] = {}
    for name in sorted(wanted, key=list(GENERATORS).index):
        path = secrets_dir / name
        value = _read(path)
        if value is not None:
            existing[name] = value
            if name not in result.created:
                result.kept.append(name)
            continue
        value = GENERATORS[name](existing)
        _write_secret(path, value)
        existing[name] = value
        result.created.append(name)

    _sync_local_urls(secrets_dir, result)
    result.kept = [n for n in result.kept if n not in result.updated]
    return result


# --- CLI ----------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pathcreators.devtools.secrets", description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, help="default: <repo>/config/secrets.manifest.yaml"
    )
    parser.add_argument("--dir", type=Path, help="secrets folder (default: <repo>/.secrets)")
    sub = parser.add_subparsers(dest="command", required=True)
    check_cmd = sub.add_parser("check", help="report missing secrets (names only)")
    check_cmd.add_argument("--env", default="local", choices=["local", "staging", "production"])
    sub.add_parser("init", help="create dev-only values for `local: generate` secrets")
    args = parser.parse_args(argv)

    manifest_path: Path = args.manifest or default_manifest_path()
    secrets_dir: Path = (args.dir or manifest_path.resolve().parent.parent / ".secrets").resolve()
    manifest = load_manifest(manifest_path)

    if args.command == "check":
        report = check(manifest, secrets_dir, args.env)
        print(format_report(report))
        return 0 if report.ok else 1

    result = init(manifest, secrets_dir)
    for name in result.created:
        print(f"  created  {name}")
    for name in result.updated:
        print(f"  updated  {name}  (new port or password; passwords are never changed)")
    for name in result.kept:
        print(f"  kept     {name}")
    print(f"Dev-only secrets ready in {secrets_dir} (values are never printed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
