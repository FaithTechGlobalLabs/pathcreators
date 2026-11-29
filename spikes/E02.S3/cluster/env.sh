# shellcheck shell=bash
# Names and ports of the E02.S3 spike cluster (port block 59080-59119, all on 127.0.0.1).
# Sourced by every script in this folder.
#
# Safety: the spike only ever acts on its own cluster, pc-e02s3. It reads only PC_E02S3_*
# overrides and sets the PC_STAGING_* names that scripts/local-staging.sh reads itself, so a
# PC_STAGING_CLUSTER or KUBECONFIG inherited from the shell (another agent's cluster) is
# ignored. Anything else refuses to run.
spike_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
repo_root=$(cd "$spike_dir/../.." && pwd)

readonly SPIKE_CLUSTER=pc-e02s3
if [ -n "${PC_E02S3_CLUSTER:-}" ] && [ "$PC_E02S3_CLUSTER" != "$SPIKE_CLUSTER" ]; then
  echo "refusing: this spike only manages the cluster $SPIKE_CLUSTER (PC_E02S3_CLUSTER=$PC_E02S3_CLUSTER)" >&2
  exit 3
fi

# Spike settings (override with PC_E02S3_*, never with PC_STAGING_*).
export PC_E02S3_API_PORT=${PC_E02S3_API_PORT:-59080}
export PC_E02S3_REGISTRY_PORT=${PC_E02S3_REGISTRY_PORT:-59081}
export PC_E02S3_HTTP_PORT=${PC_E02S3_HTTP_PORT:-59082}
export PC_E02S3_HTTPS_PORT=${PC_E02S3_HTTPS_PORT:-59083}
export PC_E02S3_DOMAIN=${PC_E02S3_DOMAIN:-e02s3.pathcreators.localtest.me}
export PC_FAKE_GITHUB_PORT=${PC_E02S3_FAKE_GITHUB_PORT:-59090}
export PC_WEBHOOK_RECEIVER_PORT=${PC_E02S3_WEBHOOK_RECEIVER_PORT:-59091}

# What scripts/local-staging.sh reads: always overwritten, never inherited.
export PC_STAGING_CLUSTER=$SPIKE_CLUSTER
export PC_STAGING_API_PORT=$PC_E02S3_API_PORT
export PC_STAGING_REGISTRY_PORT=$PC_E02S3_REGISTRY_PORT
export PC_STAGING_HTTP_PORT=$PC_E02S3_HTTP_PORT
export PC_STAGING_HTTPS_PORT=$PC_E02S3_HTTPS_PORT
export PC_STAGING_DOMAIN=$PC_E02S3_DOMAIN
export PC_STAGING_KUBECONFIG="$repo_root/.run/k3d-$SPIKE_CLUSTER.kubeconfig"

# shellcheck source=../../../scripts/lib/local-staging-env.sh
. "$repo_root/scripts/lib/local-staging-env.sh"
if [ "$PC_STAGING_CLUSTER" != "$SPIKE_CLUSTER" ] || [ "$PC_STAGING_KUBECONFIG" != "$repo_root/.run/k3d-$SPIKE_CLUSTER.kubeconfig" ]; then
  echo "refusing: cluster settings resolved to $PC_STAGING_CLUSTER / $PC_STAGING_KUBECONFIG" >&2
  exit 3
fi
export KUBECONFIG="$PC_STAGING_KUBECONFIG"

# guard_cluster: before any kubectl call, check the kubeconfig really points at pc-e02s3's API
# port (k3d names the context k3d-<cluster>).
guard_cluster() {
  [ -f "$KUBECONFIG" ] || return 0  # no cluster yet: local-staging.sh creates it and the file
  local ctx server
  ctx=$(kubectl config current-context 2>/dev/null || true)
  server=$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>/dev/null || true)
  if [ "$ctx" != "k3d-$SPIKE_CLUSTER" ] || [[ "$server" != *":$PC_E02S3_API_PORT" ]]; then
    echo "refusing: $KUBECONFIG points at context '$ctx' ($server), not k3d-$SPIKE_CLUSTER on port $PC_E02S3_API_PORT" >&2
    exit 3
  fi
}

# Spike-only state (generated passwords, the deploy SA's kubeconfig, fake GitHub data).
# Git-ignored: .run/ at the repo root.
export SPIKE_RUN="$repo_root/.run/e02s3"
mkdir -p "$SPIKE_RUN"
chmod 700 "$SPIKE_RUN"
