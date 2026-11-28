#!/usr/bin/env bash
# Local Kubernetes for orchestrator work and reconciler tests (k3d = k3s in Docker).
#
#   scripts/k3d.sh up | down | status | kubeconfig
#
# The cluster is named pc-dev (override with PC_K3D_CLUSTER), its API listens on
# 127.0.0.1:${PC_K3D_API_PORT:-58443}, Traefik is disabled (ingress comes from our own
# charts), and the kubeconfig is written to .run/k3d-<cluster>.kubeconfig instead of being
# merged into ~/.kube/config. Use it with:
#   export KUBECONFIG=$(scripts/k3d.sh kubeconfig)
# Delete the cluster when you are done: just k3d-down
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
cluster=${PC_K3D_CLUSTER:-pc-dev}
api_port=${PC_K3D_API_PORT:-58443}
kubeconfig="$repo_root/.run/k3d-${cluster}.kubeconfig"

command -v k3d >/dev/null || { echo "k3d is not installed (https://k3d.io)" >&2; exit 1; }

exists() { k3d cluster list "$cluster" >/dev/null 2>&1; }

case "${1:-}" in
  up)
    if exists; then
      echo "k3d cluster '$cluster' already exists."
    else
      k3d cluster create "$cluster" \
        --servers 1 --agents 0 \
        --api-port "127.0.0.1:${api_port}" \
        --k3s-arg "--disable=traefik@server:0" \
        --kubeconfig-update-default=false \
        --kubeconfig-switch-context=false \
        --wait --timeout 180s
    fi
    mkdir -p "$(dirname "$kubeconfig")"
    k3d kubeconfig get "$cluster" >"$kubeconfig"
    chmod 600 "$kubeconfig"
    echo "Cluster '$cluster' is ready. export KUBECONFIG=$kubeconfig"
    ;;
  down)
    if exists; then k3d cluster delete "$cluster"; else echo "No k3d cluster '$cluster'."; fi
    rm -f "$kubeconfig"
    ;;
  status)
    k3d cluster list "$cluster" 2>/dev/null || echo "No k3d cluster '$cluster'."
    ;;
  kubeconfig)
    echo "$kubeconfig"
    ;;
  *)
    echo "usage: $0 up|down|status|kubeconfig" >&2
    exit 2
    ;;
esac
