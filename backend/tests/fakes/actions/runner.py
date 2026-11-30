"""Run a GitHub Actions workflow's steps on this machine (the local stand-in for a runner).

Supports what the template's ``deploy.yml`` uses, and refuses anything else so the stand-in
can't silently diverge from the file:

* one job; ``environment`` (the caller passes the secrets that environment gives a run on
  ``main``); ``env`` at job and step level; ``permissions`` (``id-token: write`` decides whether
  the run gets ``ACTIONS_ID_TOKEN_REQUEST_*``, as on GitHub);
* ``uses: actions/checkout@…`` (the working copy *is* the checkout); no other action;
* ``run:`` with ``bash --noprofile --norc -eo pipefail`` (GitHub's default shell);
* ``if:`` ``always()``, ``success()``, ``failure()``, ``cancelled()`` and
  ``startsWith(vars.X, '…')``;
* expressions ``secrets.X``, ``vars.X``, ``github.sha``, ``github.actor``,
  ``github.event.before`` (the commit before the push; empty for **Run workflow**),
  ``job.status``.

Secret values (and ``::add-mask::`` values) are replaced by ``***`` in the captured output.
The environment starts almost empty: ``PATH``, ``HOME`` and the Docker settings, never the
caller's ``KUBECONFIG``, so a step can only reach the cluster through ``PC_KUBECONFIG``.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tests.fakes.actions.oidc import FakeActionsOidc, RunClaims

EXPR = re.compile(r"\$\{\{\s*(.+?)\s*\}\}")
STARTS_WITH = re.compile(r"^startsWith\(vars\.([A-Z_]+),\s*'([^']*)'\)$")
PASS_THROUGH = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG", "TMPDIR", "LANG")


@dataclass
class StepResult:
    name: str
    ran: bool
    code: int
    output: str


@dataclass
class WorkflowRun:
    status: str
    """``success`` or ``failure``, as GitHub's ``job.status``."""
    steps: list[StepResult] = field(default_factory=list)

    def step(self, name: str) -> StepResult:
        return next(s for s in self.steps if s.name == name)

    @property
    def log(self) -> str:
        return "\n".join(f"== {s.name} ({s.code})\n{s.output}" for s in self.steps if s.ran)


def _expr(text: str, ctx: dict[str, Any]) -> str:
    def value(match: re.Match[str]) -> str:
        expr = match.group(1)
        scope, _, name = expr.partition(".")
        table = ctx.get(scope)
        if not isinstance(table, dict) or not name:
            raise ValueError(f"the stand-in runner doesn't support ${{{{ {expr} }}}}")
        return str(table.get(name, ""))

    return EXPR.sub(value, text)


def _condition(raw: Any, ctx: dict[str, Any], status: str) -> bool:
    if raw is None:
        return status == "success"
    cond = EXPR.sub(lambda m: m.group(1), str(raw)).strip()
    if cond == "always()":
        return True
    if cond == "success()":
        return status == "success"
    if cond == "failure()":
        return status == "failure"
    if cond == "cancelled()":
        return False
    m = STARTS_WITH.match(cond)
    if m:
        return status == "success" and str(ctx["vars"].get(m.group(1), "")).startswith(m.group(2))
    raise ValueError(f"the stand-in runner doesn't support if: {raw}")


def run_workflow(
    repo: Path,
    *,
    workflow: str = ".github/workflows/deploy.yml",
    secrets: dict[str, str],
    variables: dict[str, str],
    run: RunClaims,
    oidc: FakeActionsOidc | None,
    before: str = "",
    timeout: float = 600,
) -> WorkflowRun:
    spec = yaml.safe_load((repo / workflow).read_text())
    [(job_name, job)] = spec["jobs"].items()
    permissions = {**(spec.get("permissions") or {}), **(job.get("permissions") or {})}
    ctx: dict[str, Any] = {
        "secrets": {**secrets, "GITHUB_TOKEN": "fake-github-token"},
        "vars": variables,
        "github": {"sha": run.sha, "actor": run.actor, "event.before": before},
        "job": {"status": "success"},
    }
    base = {k: os.environ[k] for k in PASS_THROUGH if k in os.environ}
    base.update(
        GITHUB_ACTIONS="true",
        CI="true",
        GITHUB_SHA=run.sha,
        GITHUB_REF=run.ref,
        GITHUB_ACTOR=run.actor,
        GITHUB_EVENT_NAME=run.event_name,
        GITHUB_REPOSITORY=run.repository,
        GITHUB_RUN_ID=str(run.run_id),
        GITHUB_RUN_ATTEMPT=str(run.run_attempt),
        GITHUB_JOB=job_name,
    )
    if permissions.get("id-token") == "write" and oidc is not None:
        url, token = oidc.register_run(run)
        base.update(ACTIONS_ID_TOKEN_REQUEST_URL=url, ACTIONS_ID_TOKEN_REQUEST_TOKEN=token)
    masks = {v for v in ctx["secrets"].values() if v}
    result = WorkflowRun(status="success")
    for i, step in enumerate(job["steps"]):
        name = step.get("name") or step.get("uses") or f"step {i + 1}"
        ctx["job"]["status"] = result.status
        if not _condition(step.get("if"), ctx, result.status):
            result.steps.append(StepResult(name, ran=False, code=0, output=""))
            continue
        if "uses" in step:
            if not str(step["uses"]).startswith("actions/checkout@"):
                raise ValueError(f"the stand-in runner can't run the action {step['uses']}")
            result.steps.append(StepResult(name, ran=True, code=0, output="(checked out)"))
            continue
        env = dict(base)
        for scope in (job.get("env") or {}, step.get("env") or {}):
            env.update({k: _expr(str(v), ctx) for k, v in scope.items()})
        script = _expr(step["run"], ctx)
        proc = subprocess.run(  # noqa: S603
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],  # noqa: S607
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        output = proc.stdout + proc.stderr
        masks |= set(re.findall(r"^::add-mask::(.+)$", output, re.M))
        for secret in sorted(masks, key=len, reverse=True):
            output = output.replace(secret, "***")
        result.steps.append(StepResult(name, ran=True, code=proc.returncode, output=output))
        if proc.returncode != 0 and not step.get("continue-on-error"):
            result.status = "failure"
    return result
