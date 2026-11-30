"""The E10.S2 demo with the real Claude Code CLI: break the build, then ask Claude "why did my
deploy fail?" and it answers from the real output.

1. **Break the build.** The starter template's ``app/main.py`` gets a missing bracket. Its real
   failure output is what Python prints running it. As the deploy run's log (GitHub Actions
   format) it goes into the fake GitHub, and the collector fetches it with the **real** GitHub
   App client (``list_run_jobs``, ``job_log_tail`` through GitHub's redirect), keeps the end and
   scrubs it. The app's logs are the **real cluster's** (Lumen's crash-looping pod on the shared
   k3d cluster, ``cluster.py``) when ``PATHCREATORS_TEST_KUBECONFIG`` is set, read as the
   namespace's deploy identity; otherwise the same broken app's output run here.
2. **Ask Claude.** The real gateway app (``demo_gateway.py``) serves the hosted MCP server with
   the team tools; Claude Code is registered the way ``creator setup`` does it (``claude mcp
   add-json`` with the built ``creator``'s ``mcp-headers``). The fake Anthropic API is scripted to
   call ``deploy_status`` (``MOCK:MCP``) and answer from what it returned.

A second builder on another team asks the same and sees only their own team. Sealed like the
E10.S1 demo: a clean environment, a throwaway HOME per device, proxies at an egress trap that
must stay empty, only generated keys and tokens. Skipped without ``claude`` or Go.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import pytest

from pathcreators.deployments.models import Deployment
from pathcreators.deployments.schemas import DeploymentOut
from pathcreators.integrations.github import GitHubAppClient
from pathcreators.integrations.kubernetes.dynamic import DynamicKubernetesApi
from pathcreators.integrations.kubernetes.logs import (
    ContainerLog,
    DeployTokenLogReader,
    FakeTeamLogReader,
    PodState,
    TeamLogReader,
)
from pathcreators.integrations.kubernetes.settings import KubernetesSettings
from pathcreators.team_context.collector import Collector, TeamTarget
from pathcreators.team_context.profile import MemberProfile, TeamProfile
from pathcreators.team_context.redact import literal_variants
from pathcreators.team_context.service import DeployStatusOut, LogsOut
from pathcreators.team_context.snapshots import MemorySnapshotStore, TeamSnapshot
from tests import creator_folders
from tests.fakes.github import running_fake_github
from tests.ports import free_ports, wait_for_port
from tests.team_context.cluster import KUBECONFIG, TEAMS, TEMPLATE, broken_main, team_namespaces

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
CLAUDE = os.environ.get("PC_CLAUDE_BIN") or shutil.which("claude")
GO = shutil.which("go")
SERVER = "pathcreators"
STATUS_TOOL = f"mcp__{SERVER}__deploy_status"
LOGS_TOOL = f"mcp__{SERVER}__app_logs"

pytestmark = pytest.mark.skipif(
    CLAUDE is None or GO is None or bool(os.environ.get("PC_SKIP_CLAUDE_CLI")),
    reason="the Claude Code CLI or Go is not installed (or PC_SKIP_CLAUDE_CLI is set)",
)


def broken_build_output(workdir: Path) -> str:
    """What the broken template app really prints: copy it, break it, run it."""
    app = workdir / "lumen"
    shutil.copytree(TEMPLATE, app, ignore=shutil.ignore_patterns(".git"))
    (app / "app" / "main.py").write_text(broken_main())
    run = subprocess.run(
        [sys.executable, "-E", "-s", "-m", "app.main"], cwd=app, capture_output=True, text=True,
        timeout=60, check=False,
    )  # fmt: skip
    assert run.returncode != 0
    assert "SyntaxError" in run.stderr, run.stderr
    return run.stderr


def actions_log(output: str, token: str) -> str:
    """The deploy job's log as GitHub Actions writes it (timestamps, groups, the error)."""
    stamp = "2026-11-29T10:01:0{}.1234567Z "
    lines = [
        "##[group]Run deploy/deploy.sh",
        "Building ghcr.io/faithtech-sandbox/bnb-lumen",
        f"Using registry token {token}",
        *output.rstrip("\n").split("\n"),
        "##[error]Process completed with exit code 1.",
        "##[group]Run deploy/report.sh failure",
        "Reported to PathCreators.",
    ]
    return "\n".join(stamp.format(min(i, 9)) + line for i, line in enumerate(lines)) + "\n"


async def lumen_world(run: Path, kube: Path | None, password: str) -> dict[str, Any]:
    """Lumen's environment as TeamContext would serve it, from real output."""
    output = broken_build_output(run)
    registry_token = "ghs_" + secrets.token_hex(18)
    with running_fake_github(run / "github") as gh:
        gh.state.add_repo(gh.org, "bnb-lumen", private=True)
        gh.add_run(
            "bnb-lumen",
            51,
            steps=[("Set up job", "success"), ("Build and deploy", "failure")],
            log=actions_log(output, registry_token),
        )
        github = GitHubAppClient(
            app_id=str(gh.app_id), private_key=gh.private_key_pem, org=gh.org, api_url=gh.api_url
        )
        reader: TeamLogReader
        namespace = TEAMS["lumen"]
        if kube is not None:
            api = DynamicKubernetesApi(
                KubernetesSettings(
                    kubernetes_kubeconfig=str(kube), kubernetes_expected_server=":59020"
                )
            )
            reader = DeployTokenLogReader(api)
        else:
            api = None
            fake = FakeTeamLogReader()
            fake.set(
                namespace,
                [
                    ContainerLog(
                        "web",
                        "web",
                        f"Starting the app with postgresql://t_lumen:{password}@teams-db/t\n"
                        + output,
                        previous=True,
                    )
                ],
                [PodState("web", "Running", False, 2, "CrashLoopBackOff")],
            )
            reader = fake
        collector = Collector(
            sessions=None,  # type: ignore[arg-type]  # the build and log paths only
            kubernetes=api,  # type: ignore[arg-type]
            logs=reader,
            github=github,
            store=MemorySnapshotStore(),
        )
        now = datetime.now(UTC)
        deployment = Deployment(
            id=uuid.uuid4(),
            commit_sha="b4d" + "0" * 37,
            run_id=51,
            run_attempt=1,
            started_at=now - timedelta(minutes=3),
        )
        literals = (
            await collector._team_literals(namespace)
            if api is not None
            else literal_variants([password])
        )
        assert literals is not None, "the team-db Secret was read"
        build = await collector._fetch_build("bnb-lumen", deployment, literals)
        assert build is not None, "the failed job is complete with a log"
        snap = TeamSnapshot(team_id=uuid.uuid4(), collected_at=now)
        await collector._read_logs(TeamTarget(snap.team_id, namespace), snap, literals)
        await github.aclose()
    assert "SyntaxError" in build.text
    assert registry_token not in build.text
    latest = DeploymentOut(
        id=deployment.id,
        commit_sha=deployment.commit_sha,
        short_sha=deployment.commit_sha[:7],
        status="failed",
        started_at=deployment.started_at,
        finished_at=now,
        log_url="https://github.com/faithtech-sandbox/bnb-lumen/actions/runs/51/attempts/1",
        actor="lena-builds",
        message=None,
    )
    status = _status(
        app_url="https://lumen.bnb.apps.example.org",
        state="failed",
        latest=latest,
        live=None,
        build=build,
    )
    logs = LogsOut(collected_at=now, pods=snap.pods, logs=snap.logs, error=snap.logs_error)
    return {
        "profile": profile("Lumen", "A food bank volunteer rota").model_dump(mode="json"),
        "status": status.model_dump(mode="json"),
        "logs": logs.model_dump(mode="json"),
    }


def _status(**kw: Any) -> DeployStatusOut:
    """A deploy view as the shared deploy service gives it."""
    kw.setdefault("team_id", uuid.uuid4())
    kw.setdefault("recent", [kw["latest"]] if kw.get("latest") is not None else [])
    return DeployStatusOut(**kw)


def profile(team: str, project: str) -> TeamProfile:
    return TeamProfile(
        team_id=uuid.uuid4(),
        team=team,
        event="Build Night Beirut",
        project=project,
        members=1,
        builders=1,
        skill_levels={"never_built": 1},
        roles={"front_end": 1},
        devices={"macos": 1},
        people=[MemberProfile(builder=True, skill_level="never_built", roles=[], device="macos")],
    )


def ember_world() -> dict[str, Any]:
    status = _status(
        app_url="https://ember.bnb.apps.example.org", state="never_deployed", latest=None, live=None
    )
    return {
        "profile": profile("Ember", "Prayer request board").model_dump(mode="json"),
        "status": status.model_dump(mode="json"),
        "logs": LogsOut(collected_at=None).model_dump(mode="json"),
    }


SERVER_ENV_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TZ")


def server_env(run: Path) -> dict[str, str]:
    """A hermetic environment for the demo's servers: only what Python needs from this
    machine, and this run's own (empty) secrets directory. Never the checkout's ``.secrets/``
    (a developer's or another worktree's database and Redis, up or not, would make the
    gateway database-backed and every model request a 500), and no proxy, ``PATHCREATORS_*``,
    ``ANTHROPIC*`` or other setting from the developer's shell."""
    return {
        **{k: os.environ[k] for k in SERVER_ENV_KEEP if k in os.environ},
        "PATHCREATORS_ENVIRONMENT": "test",
        "PATHCREATORS_LOG_JSON": "true",
        "PATHCREATORS_SECRETS_DIR": str(run / "secrets"),
    }


@dataclass
class Demo:
    run: Path
    creator: Path
    gateway: int
    trap: int
    tokens: dict[str, str]
    trap_log: Path
    password: str

    def env(self, device: str) -> dict[str, str]:
        assert CLAUDE is not None
        home = self.run / "devices" / device
        trap = f"http://127.0.0.1:{self.trap}"
        return {
            "HOME": str(home),
            "PATH": f"{Path(CLAUDE).resolve().parent}:/usr/local/bin:/usr/bin:/bin",
            "TERM": "dumb",
            "LANG": "C.UTF-8",
            "CLAUDE_CONFIG_DIR": str(home / ".claude"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "PATHCREATORS_URL": self.server,
            "CREATOR_CREDENTIAL_STORE": "file",
            "ANTHROPIC_BASE_URL": self.server,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_AUTOUPDATER": "1",
            "ENABLE_TOOL_SEARCH": "false",
            "HTTPS_PROXY": trap,
            "HTTP_PROXY": trap,
            "https_proxy": trap,
            "http_proxy": trap,
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }

    @property
    def server(self) -> str:
        return f"http://127.0.0.1:{self.gateway}"

    def run_cmd(self, device: str, argv: list[str], **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - our own argv, no shell
            argv, cwd=self.run / "devices" / device, env={**self.env(device), **env},
            capture_output=True, text=True, timeout=180, check=False,
        )  # fmt: skip

    def device(self, name: str) -> None:
        """A builder's computer after sign-in and ``creator setup``."""
        assert CLAUDE is not None
        home = self.run / "devices" / name
        (home / ".claude").mkdir(parents=True, exist_ok=True)
        store = creator_folders.config_dir(home)
        store.mkdir(parents=True, mode=0o700)
        credential = {
            "server": self.server,
            "token": self.tokens[name],
            "expires_at": "2099-01-01T00:00:00Z",
            "access_ends_at": "2099-01-01T00:00:00Z",
            "signed_in_at": "2026-01-01T00:00:00Z",
            "builder": name,
            "team_id": str(uuid.uuid4()),
            "team": name,
            "event_id": str(uuid.uuid4()),
            "event": "Build Night Beirut",
        }
        (store / "credentials.json").write_text(json.dumps({self.server: json.dumps(credential)}))
        (store / "credentials.json").chmod(0o600)
        done = self.run_cmd(name, [str(self.creator), "config", "gateway", self.server])
        assert done.returncode == 0, done.stdout + done.stderr
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"apiKeyHelper": f"{self.creator} token"})
        )
        server = {
            "type": "http",
            "url": f"{self.server}/design/mcp",
            "headersHelper": f"{self.creator} mcp-headers",
        }
        added = self.run_cmd(
            name, [CLAUDE, "mcp", "add-json", "--scope", "user", SERVER, json.dumps(server)]
        )
        assert added.returncode == 0, added.stdout + added.stderr
        assert self.tokens[name] not in (home / ".claude" / ".claude.json").read_text()

    def claude(self, device: str, prompt: str, tool: str) -> list[dict[str, Any]]:
        assert CLAUDE is not None
        done = self.run_cmd(
            device,
            [CLAUDE, "-p", prompt, "--output-format", "stream-json", "--verbose",
             "--allowedTools", tool],
        )  # fmt: skip
        return [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Demo]:
    run = tmp_path_factory.mktemp("claude-team-context")
    for sub in ("logs", "devices", "secrets"):
        (run / sub).mkdir()
    with ExitStack() as stack:
        password = secrets.token_urlsafe(18) + "/x@"
        kube = None
        if KUBECONFIG:
            cluster = stack.enter_context(team_namespaces(run))
            kube, password = cluster.orchestrator_kubeconfig, cluster.passwords["lumen"]
        world = {"lumen": anyio.run(lumen_world, run, kube, password), "ember": ember_world()}
        (run / "world.json").write_text(json.dumps(world))
        creator = run / "creator"
        subprocess.run(  # noqa: S603 - our own argv, no shell
            [GO or "go", "build", "-o", str(creator), "."], cwd=REPO / "cli", check=True,
            timeout=300,
        )  # fmt: skip
        pool_key = "sk-ant-fake-" + secrets.token_hex(16)
        (run / "pool_key").write_text(pool_key)
        tokens = {name: "pcb_" + secrets.token_urlsafe(18) for name in ("lumen", "ember")}
        (run / "tokens.json").write_text(json.dumps(tokens))
        gateway, upstream, trap = free_ports(3)
        d = Demo(run, creator, gateway, trap, tokens, run / "logs" / "trap.jsonl", password)
        base_env = server_env(run)
        py = [sys.executable, "-m"]
        commands = {
            upstream: [*py, "tests.gateway.fakes.anthropic_upstream", "--port", str(upstream),
                       "--key-file", str(run / "pool_key"),
                       "--log", str(run / "logs" / "upstream.jsonl")],
            trap: [*py, "tests.gateway.fakes.egress_trap", "--port", str(trap),
                   "--log", str(d.trap_log)],
            gateway: [*py, "tests.team_context.demo_gateway", "--port", str(gateway),
                      "--upstream-url", f"http://127.0.0.1:{upstream}",
                      "--key-file", str(run / "pool_key"),
                      "--tokens-file", str(run / "tokens.json"),
                      "--world-file", str(run / "world.json")],
        }  # fmt: skip
        procs: list[subprocess.Popen[bytes]] = []
        try:
            for port, argv in commands.items():
                log = run / "logs" / f"{port}.log"
                with log.open("wb") as out:
                    proc = subprocess.Popen(  # noqa: S603
                        argv, cwd=BACKEND, env=base_env, stdout=out, stderr=subprocess.STDOUT
                    )
                procs.append(proc)
                wait_for_port(port, proc, log, timeout=30)
            for name in tokens:
                d.device(name)
            yield d
        finally:
            for proc in procs:
                proc.terminate()
            for proc in procs:
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()


def _tool_text(events: list[dict[str, Any]]) -> str:
    for event in events:
        if event.get("type") != "user":
            continue
        for block in event.get("message", {}).get("content", []):
            if isinstance(block, dict) and block.get("type") == "tool_result":
                content = block.get("content")
                assert not block.get("is_error"), block
                if isinstance(content, str):
                    return content
                return "\n".join(
                    b.get("text", "") for b in content or [] if b.get("type") == "text"
                )
    raise AssertionError(f"no tool result in {events[-3:]}")


def _answer(events: list[dict[str, Any]]) -> str:
    (result,) = [e for e in events if e.get("type") == "result"][-1:]
    assert result.get("is_error") is False, result
    return str(result.get("result"))


def test_why_did_my_deploy_fail(demo: Demo) -> None:
    events = demo.claude(
        "lumen",
        f"Why did my deploy fail? MOCK:MCP tool={STATUS_TOOL} query=why did my deploy fail",
        STATUS_TOOL,
    )
    init = next(e for e in events if e.get("type") == "system" and e.get("subtype") == "init")
    assert STATUS_TOOL in init.get("tools", [])
    seen = _tool_text(events)
    assert "commit b4d0000, failed" in seen
    assert "failed step: Build and deploy" in seen
    assert "SyntaxError" in seen
    assert "/app/main.py" in seen or "main.py" in seen
    assert "##[error]Process completed with exit code 1." in seen
    assert "ghs_" not in seen, "the registry token in the log is removed"
    answer = _answer(events)
    assert "SyntaxError" in answer, "Claude answers from the real output"


def test_claude_reads_the_crashing_apps_logs(demo: Demo) -> None:
    events = demo.claude(
        "lumen", f"Is my app running? MOCK:MCP tool={LOGS_TOOL} query=is it running", LOGS_TOOL
    )
    seen = _tool_text(events)
    assert "SyntaxError" in seen
    assert "CrashLoopBackOff" in seen or "(before its last restart)" in seen
    assert "<<<BEGIN UNTRUSTED LOG TEXT>>>" in seen, "fenced as untrusted text"
    assert demo.password not in seen, "the team database password is removed"
    assert "[removed]" in seen


def test_another_team_sees_only_its_own(demo: Demo) -> None:
    events = demo.claude(
        "ember", f"Why did my deploy fail? MOCK:MCP tool={STATUS_TOOL} query=lumen", STATUS_TOOL
    )
    seen = _tool_text(events)
    assert "https://ember.bnb.apps.example.org" in seen
    assert "lumen" not in seen.lower()
    assert "SyntaxError" not in seen


def test_nothing_left_the_machine(demo: Demo) -> None:
    assert not demo.trap_log.exists() or demo.trap_log.read_text() == ""
