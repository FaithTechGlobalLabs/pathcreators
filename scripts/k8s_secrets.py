"""Build the ``pathcreators-app`` Kubernetes Secret from a folder of secret files.

    python scripts/k8s_secrets.py --env staging --from .secrets --namespace NS --name NAME

Prints a Secret manifest (JSON) on stdout for ``kubectl apply -f -``; never print it to a
terminal. Each manifest entry needed in ``--env`` becomes one key, named exactly like the
file, so the pods see ``/run/secrets/<name>`` just as the code sees ``.secrets/<name>``
locally (implementation-plan §6). Names owned by Terraform (``database_url``,
``redis_url``: the ``pathcreators-infra`` Secret) are skipped. A summary of names, never
values, goes to stderr. ``--strict`` fails when a needed secret is missing; entries listing
the environment under ``optional_in`` (e.g. a previous key kept only during a rotation) are
included when present and never fail ``--strict``.

Run with the backend environment (it has PyYAML): see scripts/k8s-secrets.sh.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST = REPO_ROOT / "config" / "secrets.manifest.yaml"
# Written by Terraform into the pathcreators-infra Secret (managed DB / in-cluster outputs).
INFRA_OWNED = frozenset({"database_url", "database_migrations_url", "redis_url"})


def wanted_names(manifest_path: Path, environment: str) -> list[str]:
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    return sorted(
        entry["name"]
        for entry in data["secrets"]
        if environment in entry["environments"] and entry["name"] not in INFRA_OWNED
    )


def optional_names(manifest_path: Path, environment: str) -> set[str]:
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    return {e["name"] for e in data["secrets"] if environment in e.get("optional_in", [])}


def build_secret(
    names: list[str], source: Path, namespace: str, name: str
) -> tuple[dict[str, object], list[str], list[str]]:
    data: dict[str, str] = {}
    missing: list[str] = []
    for key in names:
        path = source / key
        value = path.read_bytes() if path.is_file() else b""
        if not value.strip():
            missing.append(key)
            continue
        data[key] = base64.b64encode(value).decode("ascii")
    secret: dict[str, object] = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {
                "app.kubernetes.io/part-of": "pathcreators",
                "app.kubernetes.io/managed-by": "k8s-secrets",
            },
        },
        "data": data,
    }
    return secret, sorted(data), missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env", required=True, choices=["staging", "production"])
    parser.add_argument("--from", dest="source", type=Path, required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--name", default="pathcreators-app")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--strict", action="store_true", help="fail if a needed secret is missing")
    args = parser.parse_args(argv)

    if not args.source.is_dir():
        print(f"k8s-secrets: {args.source} is not a folder", file=sys.stderr)
        return 2
    names = wanted_names(args.manifest, args.env)
    secret, present, missing = build_secret(names, args.source, args.namespace, args.name)
    print(
        f"k8s-secrets: {args.name}: {len(present)} keys: {', '.join(present) or '-'}",
        file=sys.stderr,
    )
    optional = optional_names(args.manifest, args.env)
    needed_missing = [n for n in missing if n not in optional]
    if missing:
        print(f"k8s-secrets: not set (skipped): {', '.join(missing)}", file=sys.stderr)
        if args.strict and needed_missing:
            return 1
    json.dump(secret, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
