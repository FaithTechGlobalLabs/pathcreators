#!/usr/bin/env bash
# E14.S1 isolation suite (NFR-02): backend/tests/isolation, the entrypoint for `just isolation`
# locally and in CI.
#
#   just isolation                 everything; the cluster part needs local staging (pc-e01s2)
#   just isolation --no-cluster    only the in-process parts (tokens, repos): no cluster needed
#   just isolation -k repo         extra arguments go to pytest
#
# The cluster part uses PATHCREATORS_TEST_KUBECONFIG when it is set (CI points it at the
# staging stand-in); otherwise it asks k3d for the shared cluster's kubeconfig and keeps it in
# a fresh temporary folder, removed on exit. A missing cluster is a failure, not a skip
# (PATHCREATORS_ISOLATION_REQUIRE_CLUSTER=1): an isolation suite that skips proves nothing.
# Everything the suite creates on the cluster is named pc-e14s1-* and removed when it ends.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
cluster="${PC_STAGING_CLUSTER:-pc-e01s2}"
export PC_STAGING_API_PORT="${PC_STAGING_API_PORT:-59020}"

with_cluster=1
args=()
for arg in "$@"; do
    case "$arg" in
        --no-cluster) with_cluster=0 ;;
        *) args+=("$arg") ;;
    esac
done

if [ "$with_cluster" = 1 ]; then
    export PATHCREATORS_ISOLATION_REQUIRE_CLUSTER=1
    if [ -z "${PATHCREATORS_TEST_KUBECONFIG:-}" ]; then
        command -v k3d >/dev/null || { echo "isolation: k3d is required (or set PATHCREATORS_TEST_KUBECONFIG, or pass --no-cluster)" >&2; exit 2; }
        tmp="$(mktemp -d "${TMPDIR:-/tmp}/pc-e14s1-isolation.XXXXXX")"
        trap 'rm -rf "${tmp:?}"' EXIT
        k3d kubeconfig get "$cluster" >"$tmp/kubeconfig"
        chmod 600 "$tmp/kubeconfig"
        export PATHCREATORS_TEST_KUBECONFIG="$tmp/kubeconfig"
    fi
    echo "isolation: cluster part on $cluster (namespaces pc-e14s1-*)"
else
    unset PATHCREATORS_TEST_KUBECONFIG PATHCREATORS_ISOLATION_REQUIRE_CLUSTER
    args+=("--ignore=tests/isolation/test_cross_cluster_k8s.py")
    echo "isolation: in-process parts only (--no-cluster)"
fi

cd "$repo/backend"
if [ "$with_cluster" = 1 ] && command -v flock >/dev/null 2>&1; then
    # One run at a time on the shared cluster (the suite's namespaces have fixed names): CI,
    # the post-receive hook and a developer may start one together.
    exec 9>"${TMPDIR:-/tmp}/pc-e14s1-isolation.lock"
    flock 9
fi
uv run --frozen pytest tests/isolation -ra ${args[@]+"${args[@]}"}
