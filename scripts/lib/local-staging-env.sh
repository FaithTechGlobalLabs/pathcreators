# shellcheck shell=bash
# Shared settings for the local staging stand-in (sourced by scripts/local-staging.sh,
# scripts/deploy-local-staging.sh and the backup scripts). See scripts/local-staging.sh.
: "${repo_root:?repo_root must be set before sourcing local-staging-env.sh}"

PC_STAGING_CLUSTER=${PC_STAGING_CLUSTER:-pc-staging}
PC_STAGING_API_PORT=${PC_STAGING_API_PORT:-58450}
PC_STAGING_REGISTRY_PORT=${PC_STAGING_REGISTRY_PORT:-58451}
PC_STAGING_HTTP_PORT=${PC_STAGING_HTTP_PORT:-58480}
PC_STAGING_HTTPS_PORT=${PC_STAGING_HTTPS_PORT:-58481}
PC_STAGING_DOMAIN=${PC_STAGING_DOMAIN:-staging.pathcreators.localtest.me}

# Derived (not meant to be overridden).
PC_STAGING_REGISTRY="k3d-${PC_STAGING_CLUSTER}-registry"
PC_STAGING_HOST="${PC_STAGING_DOMAIN}"
PC_STAGING_URL="https://${PC_STAGING_HOST}:${PC_STAGING_HTTPS_PORT}"
PC_STAGING_KUBECONFIG=${PC_STAGING_KUBECONFIG:-"$repo_root/.run/k3d-${PC_STAGING_CLUSTER}.kubeconfig"}
# Images are pushed from the host to 127.0.0.1:<port> and pulled in-cluster by registry name.
PC_STAGING_PUSH_REGISTRY="127.0.0.1:${PC_STAGING_REGISTRY_PORT}"
PC_STAGING_PULL_REGISTRY="${PC_STAGING_REGISTRY}:${PC_STAGING_REGISTRY_PORT}"

print_local_staging_env() {
  cat <<ENV
export PC_STAGING_CLUSTER=$PC_STAGING_CLUSTER
export PC_STAGING_API_PORT=$PC_STAGING_API_PORT
export PC_STAGING_REGISTRY_PORT=$PC_STAGING_REGISTRY_PORT
export PC_STAGING_HTTP_PORT=$PC_STAGING_HTTP_PORT
export PC_STAGING_HTTPS_PORT=$PC_STAGING_HTTPS_PORT
export PC_STAGING_DOMAIN=$PC_STAGING_DOMAIN
export KUBECONFIG=$PC_STAGING_KUBECONFIG
ENV
}
