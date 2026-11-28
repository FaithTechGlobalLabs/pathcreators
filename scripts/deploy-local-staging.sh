#!/usr/bin/env bash
# Local CD: build the images, push them to the k3d registry, run the migration hook and roll
# out the chart on local staging, then smoke-test https://<local staging host>. The same
# build, deploy and smoke scripts run in .github/workflows/cd.yml against DigitalOcean.
#
#   scripts/deploy-local-staging.sh [--tag <tag>] [--skip-build] [--no-browser] [--expect <text>]
#
# The cluster must be up (scripts/local-staging.sh up). Uses the PC_STAGING_* variables.
# The image tag is the commit SHA; uncommitted or untracked changes get a unique
# "-dirty-<time>" suffix. Pods run the pushed images by digest, as in CD, and after a
# passing smoke test the images are promoted to staged-<tag> (CD's gate for production).
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=scripts/lib/local-staging-env.sh
. "$repo_root/scripts/lib/local-staging-env.sh"
export KUBECONFIG="$PC_STAGING_KUBECONFIG"

tag="" build=1 browser=1 expect=""
while [ $# -gt 0 ]; do
  case "$1" in
    --tag) tag=$2; shift 2 ;;
    --skip-build) build=0; shift ;;
    --no-browser) browser=0; shift ;;
    --expect) expect=$2; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

for tool in docker k3d kubectl helm; do
  command -v "$tool" >/dev/null || { echo "$tool is not installed. See docs/engineering/local-staging.md" >&2; exit 1; }
done

started=$(date +%s)
k3d cluster list "$PC_STAGING_CLUSTER" >/dev/null 2>&1 || {
  echo "No cluster $PC_STAGING_CLUSTER. Start it with: just local-staging-up" >&2
  exit 1
}
mkdir -p "$(dirname "$KUBECONFIG")" "$repo_root/.run"
(umask 077 && k3d kubeconfig get "$PC_STAGING_CLUSTER" >"$KUBECONFIG")

if [ -z "$tag" ]; then
  tag=$(git -C "$repo_root" rev-parse --short=12 HEAD)
  if [ -n "$(git -C "$repo_root" status --porcelain)" ]; then
    tag="$tag-dirty-$(date +%s)"
  fi
fi

if [ "$build" -eq 1 ]; then
  "$repo_root/scripts/build-images.sh" --registry "$PC_STAGING_PUSH_REGISTRY" --tag "$tag" --push
fi

digests=$("$repo_root/scripts/image-digests.sh" "$PC_STAGING_PUSH_REGISTRY" "$tag")
backend_digest=$(printf '%s\n' "$digests" | sed -n 's/^backend=//p')
web_digest=$(printf '%s\n' "$digests" | sed -n 's/^web=//p')

"$repo_root/scripts/helm-deploy.sh" --env local-staging --tag "$tag" \
  --backend-digest "$backend_digest" --web-digest "$web_digest" \
  --registry "$PC_STAGING_PULL_REGISTRY" --domain "$PC_STAGING_DOMAIN"

ca="$repo_root/.run/${PC_STAGING_CLUSTER}-ca.crt"
"$repo_root/scripts/local-staging.sh" ca >"$ca"
smoke=(--cacert "$ca" --timeout 180)
[ "$browser" -eq 1 ] && smoke+=(--browser)
[ -n "$expect" ] && smoke+=(--expect "$expect")
"$repo_root/scripts/smoke-test.sh" "$PC_STAGING_URL" "${smoke[@]}"
"$repo_root/scripts/promote-images.sh" "$PC_STAGING_PUSH_REGISTRY" "$tag" "staged-$tag"

echo
echo "Deployed $tag to local staging in $(($(date +%s) - started))s: $PC_STAGING_URL"
echo "(trust the local CA with: curl --cacert $ca …)"
