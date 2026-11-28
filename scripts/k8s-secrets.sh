#!/usr/bin/env bash
# Sync app secrets into the cluster as the pathcreators-app Secret (one key per file).
#
#   scripts/k8s-secrets.sh apply --env staging|production --from <dir> \
#       [--namespace pathcreators-system] [--name pathcreators-app] [--strict]
#
# <dir> holds one file per secret, named as in config/secrets.manifest.yaml: ./.secrets
# locally; in CD a temporary folder written from the GitHub environment's secrets. Values
# go straight from the files into `kubectl apply`; nothing is printed but names.
# Uses the current KUBECONFIG.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
[ "${1:-}" = apply ] || { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
shift

namespace=pathcreators-system
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --namespace) namespace=$2; shift 2 ;;
    --from) args+=(--from "$(cd "$2" && pwd)"); shift 2 ;;
    *) args+=("$1"); shift ;;
  esac
done

context=$(kubectl config current-context 2>/dev/null) || {
  echo "k8s-secrets: no kubectl context. Set KUBECONFIG to the target cluster first." >&2
  exit 1
}
echo "k8s-secrets: target context $context, namespace $namespace."

manifest_json=$(cd "$repo_root/backend" && uv run --frozen --quiet python "$repo_root/scripts/k8s_secrets.py" \
  --namespace "$namespace" "${args[@]}")
printf '%s\n' "$manifest_json" | kubectl apply -f - >/dev/null
unset manifest_json
echo "k8s-secrets: applied to namespace $namespace."
