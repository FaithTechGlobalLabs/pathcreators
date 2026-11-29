"""The starter template's database wiring (E07.S5 T1: DATA-02, D-08), without a cluster: the
pod's credentials come only from Secret ``team-db``, migrations run in an init container before
the new version serves, and the local Postgres matches the teams server. The migrations on a real
team database are ``tests/db/test_template_migrations.py``; the whole pipeline on the local
staging cluster is ``tests/db/app_database``."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "templates" / "team-repo"


def deployment() -> dict[str, Any]:
    docs = list(yaml.safe_load_all((TEMPLATE / "deploy/k8s/app.yaml").read_text()))
    result: dict[str, Any] = next(d for d in docs if d["kind"] == "Deployment")
    return result


def test_migrations_run_from_the_same_image_before_the_app_starts() -> None:
    pod = deployment()["spec"]["template"]["spec"]
    [init] = pod["initContainers"]
    [app] = pod["containers"]
    assert init["name"] == "migrate"
    assert init["command"] == ["python", "-m", "app.migrate"]
    assert init["image"] == app["image"] == "${IMAGE}"  # the digest just built, never a tag
    # Same restrictions as the app (Pod Security "restricted", the LimitRange).
    assert init["securityContext"] == app["securityContext"]
    assert init["resources"]["limits"]["memory"] == "256Mi"


def test_the_old_version_serves_until_the_new_one_has_migrated_and_is_ready() -> None:
    spec = deployment()["spec"]
    assert spec["strategy"] == {
        "type": "RollingUpdate",
        "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0},
    }


def test_credentials_come_only_from_the_team_db_secret() -> None:
    pod = deployment()["spec"]["template"]["spec"]
    for container in [*pod["initContainers"], *pod["containers"]]:
        env = {e["name"]: e for e in container["env"]}
        assert env["DATABASE_URL"] == {
            "name": "DATABASE_URL",
            "valueFrom": {"secretKeyRef": {"name": "team-db", "key": "database_url"}},
        }
        assert not any(
            "value" in e and re.search(r"postgres(ql)?://", e["value"]) for e in env.values()
        )
        assert {"name": "team-db-ca", "mountPath": "/etc/team-db", "readOnly": True} in container[
            "volumeMounts"
        ]
    [ca] = [v for v in pod["volumes"] if v["name"] == "team-db-ca"]
    assert ca["secret"]["secretName"] == "team-db"
    assert pod["automountServiceAccountToken"] is False


def test_the_image_carries_the_migrations() -> None:
    dockerfile = (TEMPLATE / "Dockerfile").read_text()
    assert "COPY migrations ./migrations" in dockerfile
    assert "migrations" not in (TEMPLATE / ".dockerignore").read_text().split()


def test_the_local_database_is_the_teams_servers_major_version_and_only_local() -> None:
    compose = yaml.safe_load((TEMPLATE / "docker-compose.yml").read_text())
    db = compose["services"]["db"]
    local = re.search(
        r"postgres:(\d+)-alpine",
        (ROOT / "infra/terraform/modules/local-data/variables.tf").read_text(),
    )
    stand_in = re.search(
        r"postgres:(\d+)", (ROOT / "backend/tests/db/k8s/teams_postgres.yaml").read_text()
    )
    assert local
    assert stand_in
    major = re.match(r"postgres:(\d+)-alpine@sha256:[0-9a-f]{64}$", db["image"])
    assert major, "pin the local Postgres by digest"
    assert major.group(1) == local.group(1) == stand_in.group(1) == "16"
    for service in compose["services"].values():
        for port in service.get("ports", []):
            assert port.startswith("127.0.0.1:"), port  # never reachable from the network
    # No password anywhere: trust, on a port only this computer can reach.
    assert db["environment"] == {"POSTGRES_HOST_AUTH_METHOD": "trust"}
    for name in ("migrate", "web"):
        url = compose["services"][name]["environment"]["DATABASE_URL"]
        assert url == "postgresql://app@db:5432/app?sslmode=disable"
    assert compose["services"]["web"]["depends_on"] == {
        "migrate": {"condition": "service_completed_successfully"}
    }


def test_the_local_role_has_a_team_roles_rights_and_no_more() -> None:
    """The same grants as ``TeamsDatabaseAdmin.provision`` (ADR-005), so a migration that
    needs more fails on the laptop first."""
    sql = (TEMPLATE / "db/local-init.sql").read_text()
    assert "CREATE ROLE app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE" in sql
    assert "REVOKE ALL ON DATABASE app FROM PUBLIC;" in sql
    assert "GRANT CONNECT, TEMPORARY ON DATABASE app TO app;" in sql
    assert "GRANT USAGE, CREATE ON SCHEMA public TO app;" in sql
    assert "OWNER" not in sql.upper()  # the admin owns the database, not the app
    admin = (ROOT / "backend/src/pathcreators/integrations/teams_database/admin.py").read_text()
    assert "GRANT CONNECT, TEMPORARY ON DATABASE" in admin
    assert "GRANT USAGE, CREATE ON SCHEMA public TO" in admin


def test_the_tests_use_the_template_driver_version() -> None:
    template = dict(
        line.split("==") for line in (TEMPLATE / "requirements.txt").read_text().split()
    )
    project = tomllib.loads((ROOT / "backend/pyproject.toml").read_text())
    assert f"pg8000=={template['pg8000']}" in project["dependency-groups"]["dev"]


def test_the_app_no_longer_creates_tables_itself() -> None:
    main = (TEMPLATE / "app/main.py").read_text()
    assert "CREATE TABLE" not in main
    first = (TEMPLATE / "migrations/001_create_visits.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS visits" in first  # safe where the old app made it


def test_the_docs_explain_the_local_database_and_migrations() -> None:
    readme = (TEMPLATE / "README.md").read_text()
    for needed in (
        "docker compose up --build",
        "migrations/002_add_visit_page.sql",
        "Never edit or rename a file that has already been deployed",
        "can't create databases",
        "team-db",
    ):
        assert needed in readme, needed
    claude = (TEMPLATE / "CLAUDE.md").read_text()
    assert "new migration file" in claude
    assert "CREATE TABLE IF NOT EXISTS ...`), as `app/main.py` does" not in claude
