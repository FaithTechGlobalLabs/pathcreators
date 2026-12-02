"""Read a Terraform root's outputs without ever running init, plan or apply (read-only).

    python3 scripts/tf_outputs.py infra/terraform/envs/staging/10-infra cluster_endpoint --raw
    python3 scripts/tf_outputs.py infra/terraform/envs/staging/10-infra teams_db   # JSON

Used by scripts/staging-do-values.sh and scripts/staging_do_smoke.py
(docs/engineering/staging-on-digitalocean.md). Where it looks, first hit wins:

1. ``$PC_TFSTATE_DIR/<env>/<root>/terraform.tfstate``, the live state outside every checkout
   (``<env>/<root>`` are the root directory's last two parts, e.g. ``staging/10-infra``).
2. The root's own local state: ``.state/terraform.tfstate``, then ``terraform.tfstate``.
3. ``terraform -chdir=<root> output -json``, only when the root is initialised (``.terraform/``).

A state file is read as JSON (its ``outputs``), so a fresh worktree needs no ``terraform init``.
Outputs can hold secrets: print only what you need, and never a sensitive output.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


class OutputsError(RuntimeError):
    """The outputs can't be read, with what to do about it."""


def state_candidates(root: Path, env: dict[str, str] | None = None) -> list[Path]:
    env = dict(os.environ) if env is None else env
    found: list[Path] = []
    state_dir = env.get("PC_TFSTATE_DIR")
    if state_dir:
        found.append(Path(state_dir) / root.parent.name / root.name / "terraform.tfstate")
    found += [root / ".state" / "terraform.tfstate", root / "terraform.tfstate"]
    return found


def read_outputs(root: Path, env: dict[str, str] | None = None) -> dict[str, Any]:
    """``{name: value}`` for every output of the Terraform root at ``root``."""
    root = root.resolve()
    for state in state_candidates(root, env):
        if state.is_file():
            data = json.loads(state.read_text(encoding="utf-8"))
            return {name: out.get("value") for name, out in data.get("outputs", {}).items()}
    if (root / ".terraform").is_dir():
        run = subprocess.run(  # noqa: S603 - fixed arguments, read-only
            ["terraform", f"-chdir={root}", "output", "-json"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        if run.returncode != 0:
            raise OutputsError(f"terraform output failed in {root}: {run.stderr.strip()[:300]}")
        return {name: out.get("value") for name, out in json.loads(run.stdout).items()}
    tried = ", ".join(str(p) for p in state_candidates(root, env))
    raise OutputsError(
        f"no Terraform state for {root.name}: tried {tried}. Set PC_TFSTATE_DIR to the folder "
        "that holds <env>/<root>/terraform.tfstate (docs/engineering/staging-on-digitalocean.md)."
    )


def output(root: Path, name: str, env: dict[str, str] | None = None) -> Any:
    outputs = read_outputs(root, env)
    if name not in outputs:
        known = ", ".join(sorted(outputs))
        raise OutputsError(f"{root.name} has no output {name!r} (has: {known})")
    return outputs[name]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path, help="the Terraform root directory")
    parser.add_argument("name", help="the output's name")
    parser.add_argument("--raw", action="store_true", help="print a string output as is")
    args = parser.parse_args(argv)
    try:
        value = output(args.root, args.name)
    except OutputsError as error:
        print(f"tf_outputs: {error}", file=sys.stderr)
        return 1
    if args.raw:
        if not isinstance(value, (str, int, float, bool)):
            print(f"tf_outputs: {args.name} is not a plain value; drop --raw", file=sys.stderr)
            return 1
        print(str(value).lower() if isinstance(value, bool) else value)
    else:
        print(json.dumps(value))
    return 0


if __name__ == "__main__":
    sys.exit(main())
