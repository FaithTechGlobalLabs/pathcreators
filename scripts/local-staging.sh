#!/usr/bin/env bash
# Local staging: a k3d cluster that stands in for DigitalOcean staging (ADR-011).
#
#   scripts/local-staging.sh up          create the registry + cluster, then terraform apply
#                                        infra/terraform/envs/local (add-ons, Postgres, Redis,
#                                        namespace, secrets). Idempotent: re-run to converge.
#   scripts/local-staging.sh apply       terraform apply only (cluster must exist)
#   scripts/local-staging.sh secrets     (re)sync the app secrets from .secrets/ into the cluster
#   scripts/local-staging.sh stop|start  pause / resume the cluster (keeps all data)
#   scripts/local-staging.sh down        delete the cluster and its registry (wipes all data)
#   scripts/local-staging.sh recreate    down, then up
#   scripts/local-staging.sh status | kubeconfig | env | url | ca
#
# The layout mirrors DO staging: a "system" node (server) and a tainted "teams" node (agent),
# the shared Envoy Gateway (Gateway API, ADR-012) behind the k3d load balancer,
# cert-manager with a local CA, metrics-server,
# and a k3d-managed registry for locally built images. Traefik and the k3s-bundled
# metrics-server are disabled so the add-ons come from Terraform, exactly as on DO.
#
# Everything binds to 127.0.0.1. Override names and ports with these variables (defaults in
# brackets); every command must see the same values:
#   PC_STAGING_CLUSTER        [pc-staging]                  k3d names containers k3d-<name>-*
#   PC_STAGING_API_PORT       [58450]                       Kubernetes API
#   PC_STAGING_REGISTRY_PORT  [58451]                       registry k3d-<cluster>-registry
#   PC_STAGING_HTTP_PORT      [58480]                       gateway HTTP (redirects to HTTPS)
#   PC_STAGING_HTTPS_PORT     [58481]                       gateway HTTPS
#   PC_STAGING_DOMAIN         [staging.pathcreators.localtest.me]  the zone; the app is on its apex,
#                             services on subdomains (*.localtest.me resolves to 127.0.0.1)
#
# Terraform state lives in the cluster itself (kubernetes backend, Secret in kube-system), so
# whoever holds the kubeconfig can re-apply, and deleting the cluster deletes the state.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=scripts/lib/local-staging-env.sh
. "$repo_root/scripts/lib/local-staging-env.sh"

tf_dir="$repo_root/infra/terraform/envs/local"
# Every kubectl/helm call below must target this cluster, never the user's default context.
export KUBECONFIG="$PC_STAGING_KUBECONFIG"

need() { command -v "$1" >/dev/null || { echo "$1 is not installed. See docs/engineering/local-staging.md" >&2; exit 1; }; }

cluster_exists() { k3d cluster list "$PC_STAGING_CLUSTER" >/dev/null 2>&1; }
registry_exists() { k3d registry list "$PC_STAGING_REGISTRY" >/dev/null 2>&1; }

port_free() {
  # True when nothing listens on 127.0.0.1:$1 (or on all interfaces).
  ! (ss -ltnH 2>/dev/null || netstat -an 2>/dev/null) | awk '{print $4}' | grep -Eq "(^|[:.])$1\$"
}

check_ports() {
  local busy=()
  for p in "$@"; do port_free "$p" || busy+=("$p"); done
  if [ ${#busy[@]} -gt 0 ]; then
    echo "These ports are already in use: ${busy[*]}. Pick others with the PC_STAGING_*_PORT variables." >&2
    exit 1
  fi
}

write_kubeconfig() {
  mkdir -p "$(dirname "$PC_STAGING_KUBECONFIG")"
  (umask 077 && k3d kubeconfig get "$PC_STAGING_CLUSTER" >"$PC_STAGING_KUBECONFIG")
}

create_registry() {
  if registry_exists; then
    echo "Registry $PC_STAGING_REGISTRY already exists."
    return
  fi
  check_ports "$PC_STAGING_REGISTRY_PORT"
  # k3d prefixes the container name with k3d-.
  k3d registry create "${PC_STAGING_REGISTRY#k3d-}" --port "127.0.0.1:${PC_STAGING_REGISTRY_PORT}"
}

create_cluster() {
  if cluster_exists; then
    echo "Cluster $PC_STAGING_CLUSTER already exists."
    return
  fi
  check_ports "$PC_STAGING_API_PORT" "$PC_STAGING_HTTP_PORT" "$PC_STAGING_HTTPS_PORT"
  k3d cluster create "$PC_STAGING_CLUSTER" \
    --servers 1 --agents 1 \
    --api-port "127.0.0.1:${PC_STAGING_API_PORT}" \
    --port "127.0.0.1:${PC_STAGING_HTTP_PORT}:80@loadbalancer" \
    --port "127.0.0.1:${PC_STAGING_HTTPS_PORT}:443@loadbalancer" \
    --registry-use "${PC_STAGING_REGISTRY}:${PC_STAGING_REGISTRY_PORT}" \
    --k3s-arg "--disable=traefik@server:0" \
    --k3s-arg "--disable=metrics-server@server:0" \
    --k3s-node-label "pathcreators.io/pool=system@server:0" \
    --k3s-node-label "pathcreators.io/pool=teams@agent:0" \
    --k3s-arg "--node-taint=pathcreators.io/pool=teams:NoSchedule@agent:0" \
    --kubeconfig-update-default=false \
    --kubeconfig-switch-context=false \
    --wait --timeout 240s
}

tf() {
  need terraform
  terraform -chdir="$tf_dir" "$@"
}

tf_apply() {
  write_kubeconfig
  # State is stored as a Secret in the cluster (backend "kubernetes").
  tf init -input=false -reconfigure \
    -backend-config="config_path=$PC_STAGING_KUBECONFIG" \
    -backend-config="secret_suffix=pathcreators-local" >/dev/null
  tf apply -input=false -auto-approve \
    -var "kubeconfig_path=$PC_STAGING_KUBECONFIG" \
    -var "base_domain=$PC_STAGING_DOMAIN" \
    -var "https_port=$PC_STAGING_HTTPS_PORT"
}

sync_secrets() {
  write_kubeconfig
  # App secrets (session_secret, …) come from .secrets/, generated dev-only values.
  # database_url and redis_url are owned by Terraform (Secret pathcreators-infra).
  if [ ! -f "$repo_root/.secrets/session_secret" ]; then
    (cd "$repo_root/backend" && uv run --frozen python -m pathcreators.devtools.secrets --dir ../.secrets init >/dev/null)
  fi
  "$repo_root/scripts/k8s-secrets.sh" apply --env staging --from "$repo_root/.secrets" \
    --namespace pathcreators-system --name pathcreators-app
}

case "${1:-}" in
  up)
    need k3d; need kubectl; need docker; need helm
    create_registry
    create_cluster
    tf_apply
    sync_secrets
    echo
    echo "Local staging is up."
    echo "  export KUBECONFIG=$PC_STAGING_KUBECONFIG"
    echo "  Deploy the app: just deploy-local-staging   then open $PC_STAGING_URL"
    ;;
  apply)
    cluster_exists || { echo "No cluster $PC_STAGING_CLUSTER; run: $0 up" >&2; exit 1; }
    tf_apply
    ;;
  secrets)
    sync_secrets
    ;;
  stop)
    k3d cluster stop "$PC_STAGING_CLUSTER"
    ;;
  start)
    k3d cluster start "$PC_STAGING_CLUSTER" --wait
    write_kubeconfig
    ;;
  down)
    # Registry first: it shares the cluster's Docker network, which k3d removes last.
    if registry_exists; then k3d registry delete "$PC_STAGING_REGISTRY"; fi
    if cluster_exists; then k3d cluster delete "$PC_STAGING_CLUSTER"; else echo "No cluster $PC_STAGING_CLUSTER."; fi
    docker network rm "k3d-$PC_STAGING_CLUSTER" >/dev/null 2>&1 || true
    rm -f "$PC_STAGING_KUBECONFIG"
    ;;
  recreate)
    "$0" down
    "$0" up
    ;;
  status)
    k3d cluster list "$PC_STAGING_CLUSTER" 2>/dev/null || echo "No cluster $PC_STAGING_CLUSTER."
    k3d registry list "$PC_STAGING_REGISTRY" 2>/dev/null || true
    if cluster_exists; then
      write_kubeconfig
      KUBECONFIG=$PC_STAGING_KUBECONFIG kubectl get nodes -L pathcreators.io/pool
      KUBECONFIG=$PC_STAGING_KUBECONFIG kubectl -n pathcreators-system get deploy,statefulset,pods 2>/dev/null || true
    fi
    echo "URL: $PC_STAGING_URL"
    ;;
  kubeconfig)
    write_kubeconfig
    echo "$PC_STAGING_KUBECONFIG"
    ;;
  env)
    print_local_staging_env
    ;;
  url)
    echo "$PC_STAGING_URL"
    ;;
  ca)
    # The local CA certificate (public part only), for curl --cacert or a browser trust store.
    write_kubeconfig
    KUBECONFIG=$PC_STAGING_KUBECONFIG kubectl -n cert-manager get secret pathcreators-local-ca \
      -o jsonpath='{.data.ca\.crt}' | base64 -d
    ;;
  *)
    sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
