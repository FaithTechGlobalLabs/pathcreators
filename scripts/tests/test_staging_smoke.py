"""scripts/tf_outputs.py, scripts/staging-do-values.sh and scripts/staging_do_smoke.py: Terraform
outputs read from a state file without Terraform, the smoke accounts' names, the throwaway
event's times and the cleanup step."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from conftest import REPO_ROOT

SCRIPTS = REPO_ROOT / "scripts"
STAGING = REPO_ROOT / "infra" / "terraform" / "envs" / "staging"


def _load(name: str) -> ModuleType:
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tf = _load("tf_outputs")
smoke = _load("staging_do_smoke")


def _state(outputs: dict[str, Any]) -> str:
    return json.dumps(
        {
            "version": 4,
            "terraform_version": "1.9.0",
            "outputs": {
                k: {"value": v, "type": "string", "sensitive": False} for k, v in outputs.items()
            },
            "resources": [],
        }
    )


INFRA_OUT = {
    "cluster_endpoint": "https://localhost:6443",
    "teams_db": {"private_host": "localhost", "port": 25060, "host": "localhost"},
    "platform_db": {"private_host": "localhost", "port": 25061, "host": "localhost"},
    "cache": {"private_host": "localhost", "port": 25062, "host": "localhost"},
}
CLUSTER_OUT = {"domain": "staging.example.org", "apps_cluster_issuer": "letsencrypt"}


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    for root, outputs in (("10-infra", INFRA_OUT), ("20-cluster", CLUSTER_OUT)):
        folder = tmp_path / "staging" / root
        folder.mkdir(parents=True)
        (folder / "terraform.tfstate").write_text(_state(outputs), encoding="utf-8")
    return tmp_path


# --- tf_outputs --------------------------------------------------------------------------------


def test_reads_outputs_from_the_state_in_pc_tfstate_dir(state_dir: Path, tmp_path: Path) -> None:
    root = tmp_path / "checkout" / "staging" / "10-infra"  # not initialised: no .terraform/
    root.mkdir(parents=True)
    env = {"PC_TFSTATE_DIR": str(state_dir)}
    assert tf.output(root, "teams_db", env)["private_host"] == "localhost"
    assert tf.read_outputs(root, env)["cluster_endpoint"] == "https://localhost:6443"


def test_falls_back_to_the_roots_local_state(tmp_path: Path) -> None:
    root = tmp_path / "staging" / "20-cluster"
    (root / ".state").mkdir(parents=True)
    (root / ".state" / "terraform.tfstate").write_text(_state(CLUSTER_OUT), encoding="utf-8")
    assert tf.output(root, "domain", {}) == "staging.example.org"


def test_says_where_it_looked_when_there_is_no_state(tmp_path: Path) -> None:
    root = tmp_path / "staging" / "10-infra"
    root.mkdir(parents=True)
    with pytest.raises(tf.OutputsError, match="PC_TFSTATE_DIR"):
        tf.read_outputs(root, {})
    (root / "terraform.tfstate").write_text(_state(INFRA_OUT), encoding="utf-8")
    with pytest.raises(tf.OutputsError, match="no output 'nope'"):
        tf.output(root, "nope", {})


def test_never_runs_terraform_when_a_state_file_is_there(
    state_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "staging" / "10-infra"
    (root / ".terraform").mkdir(parents=True)

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("terraform must not run")

    monkeypatch.setattr(tf.subprocess, "run", boom)
    assert tf.output(root, "cache", {"PC_TFSTATE_DIR": str(state_dir)})["port"] == 25062


def test_cli_prints_raw_strings_and_json(state_dir: Path) -> None:
    env = {**os.environ, "PC_TFSTATE_DIR": str(state_dir)}
    run = lambda *a: subprocess.run(  # noqa: E731
        [sys.executable, str(SCRIPTS / "tf_outputs.py"), *a],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    raw = run(str(STAGING / "20-cluster"), "domain", "--raw")
    assert (raw.returncode, raw.stdout) == (0, "staging.example.org\n")
    obj = run(str(STAGING / "10-infra"), "teams_db")
    assert json.loads(obj.stdout)["port"] == 25060
    bad = run(str(STAGING / "10-infra"), "teams_db", "--raw")
    assert bad.returncode == 1
    assert "drop --raw" in bad.stderr


def test_staging_do_values_reads_the_state_without_terraform(state_dir: Path) -> None:
    env = {**os.environ, "PC_TFSTATE_DIR": str(state_dir), "PATH": "/usr/bin:/bin"}
    env["PATH"] = f"{Path(sys.executable).parent}:{env['PATH']}"  # python3, but no terraform
    run = subprocess.run(
        ["bash", str(SCRIPTS / "staging-do-values.sh"), "configmap"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=60,
    )
    assert run.returncode == 0, run.stderr
    assert '"https://gateway.staging.example.org"' in run.stdout


# --- staging_do_smoke ------------------------------------------------------------------------


def test_the_smoke_event_passes_the_apps_event_rules() -> None:
    validation = pytest.importorskip("pathcreators.domain.events.validation")
    now = datetime(2026, 12, 2, 20, 0, 17, tzinfo=UTC)
    body = smoke.smoke_event(now)
    at = {k: datetime.fromisoformat(v) for k, v in body.items() if k.endswith("_at")}
    draft = validation.EventDraft(
        name=body["name"],
        timezone=body["timezone"],
        max_teams=body["max_teams"],
        max_team_size=body["max_team_size"],
        quota_ai_tokens=body["default_quotas"]["ai_tokens"],
        quota_ai_requests=body["default_quotas"]["ai_requests"],
        quota_design_requests=body["default_quotas"]["design_requests"],
        spend_cap_usd=body["spend_cap_usd"],
        **at,
    )
    assert validation.validate(draft, now) == {}
    # It ends about an hour after the run, not hours later.
    assert at["ends_at"] - now <= timedelta(hours=1, minutes=10)


class FakePerson:
    def __init__(self, email: str, user: dict[str, Any], answers: dict[str, Any]) -> None:
        self.email = email
        self.user = user
        self.answers = answers
        self.calls: list[tuple[str, str, Any]] = []

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        self.calls.append((method, path, body))
        return self.answers.get(f"{method} {path}", (200, {}))


class FakeCtx:
    def __init__(self, people: dict[str, FakePerson], ids: dict[str, str]) -> None:
        self.people = people
        self.ids = ids

    def person(self, address: str) -> FakePerson:
        return self.people[address]


@pytest.fixture(autouse=True)
def _no_results() -> None:
    smoke.RESULTS.clear()


def test_smoke_accounts_get_plain_names_through_the_profile_api() -> None:
    renamed = {"id": "u1", "display_name": "Smoke Organiser"}
    person = FakePerson(
        smoke.MANAGER,
        {"id": "u1", "display_name": "__Host-pc_session"},
        {"PATCH /api/auth/me": (200, renamed)},
    )
    smoke.Person.ensure_name(person)  # type: ignore[arg-type]
    assert person.calls == [("PATCH", "/api/auth/me", {"display_name": "Smoke Organiser"})]
    assert person.user == renamed
    smoke.Person.ensure_name(person)  # type: ignore[arg-type]
    assert len(person.calls) == 1, "a right name is left alone"
    assert set(smoke.NAMES) == {smoke.ADMIN, smoke.MANAGER, smoke.LEADER, smoke.MEMBER}


def _cleanup(starts_in: timedelta, close: tuple[int, Any]) -> tuple[FakePerson, FakePerson]:
    starts = (datetime.now(UTC) + starts_in).isoformat()
    manager = FakePerson(
        smoke.MANAGER,
        {},
        {
            "POST /api/events/ev1/window/close": close,
            "GET /api/events/ev1": (200, {"starts_at": starts, "ends_at": "2026-12-02T21:07:00Z"}),
        },
    )
    leader = FakePerson(smoke.LEADER, {}, {})
    ctx = FakeCtx({smoke.MANAGER: manager, smoke.LEADER: leader}, {"event": "ev1", "team": "t1"})
    smoke.step_cleanup(ctx)  # type: ignore[arg-type]
    return manager, leader


def test_cleanup_closes_ai_access_and_withdraws_the_team_before_the_event() -> None:
    manager, leader = _cleanup(timedelta(minutes=2), (200, {}))
    assert manager.calls[0][:2] == ("POST", "/api/events/ev1/window/close")
    assert leader.calls == [("POST", "/api/teams/t1/withdraw", None)]
    assert all(ok for _, ok, _ in smoke.RESULTS)


def test_cleanup_after_the_start_leaves_the_team_and_accepts_a_closed_window() -> None:
    closed = (409, {"detail": {"code": "window_already_closed", "message": "…"}})
    _manager, leader = _cleanup(-timedelta(minutes=30), closed)
    assert leader.calls == [], "the app refuses a withdrawal once the event has started"
    assert all(ok for _, ok, _ in smoke.RESULTS)
    assert any("ends at" in detail for _, _, detail in smoke.RESULTS)


def test_cleanup_fails_loudly_when_ai_access_will_not_close() -> None:
    _cleanup(timedelta(minutes=2), (500, {"detail": "boom"}))
    assert not smoke.RESULTS[0][1]


def test_cleanup_without_a_smoke_event_does_nothing() -> None:
    smoke.step_cleanup(FakeCtx({}, {}))  # type: ignore[arg-type]
    assert [(smoke.RESULTS[0][0], True, smoke.RESULTS[0][2])] == smoke.RESULTS
    assert "cleanup" in smoke.STEPS
