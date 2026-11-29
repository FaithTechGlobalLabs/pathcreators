#!/usr/bin/env bash
# Puts the app live. .github/workflows/deploy.yml runs this on every push to main; you don't
# need to run it yourself.
#
# It reads (PathCreators sets these when it creates the repository; nothing is committed):
#   PC_KUBECONFIG   Actions secret: access to your team's own namespace only, nothing else
#   PC_IMAGE        Actions variable: where the image is pushed, e.g. ghcr.io/<org>/<repo>
#   PC_IMAGE_PULL   Actions variable: the same image as the cluster names it (often the same)
#   PC_TEAM         Actions variable: your team's short name
#   GITHUB_SHA      set by GitHub: the commit being deployed
set -euo pipefail
: "${PC_KUBECONFIG:?missing the Actions secret PC_KUBECONFIG; ask your event manager}"
: "${PC_IMAGE:?missing the Actions variable PC_IMAGE; ask your event manager}"
: "${PC_TEAM:?missing the Actions variable PC_TEAM; ask your event manager}"
: "${GITHUB_SHA:?}"
cd "$(dirname "$0")/.."

kubeconfig=$(mktemp)
trap 'rm -f "$kubeconfig"' EXIT
printf '%s' "$PC_KUBECONFIG" >"$kubeconfig"
chmod 600 "$kubeconfig"
k() { kubectl --kubeconfig "$kubeconfig" "$@"; }

echo "::group::Build $PC_IMAGE:$GITHUB_SHA"
docker build --quiet -t "$PC_IMAGE:$GITHUB_SHA" .
docker push --quiet "$PC_IMAGE:$GITHUB_SHA" >/dev/null
digest=$(docker inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$PC_IMAGE:$GITHUB_SHA" |
  grep -m1 "^$PC_IMAGE@" | cut -d@ -f2)
echo "::endgroup::"

# Deploy the exact image just built, by its digest: a tag can be overwritten, a digest can't.
image="${PC_IMAGE_PULL:-$PC_IMAGE}@$digest"
echo "Deploying $image"
export IMAGE="$image" TEAM_NAME="$PC_TEAM"
envsubst '${IMAGE} ${TEAM_NAME}' <deploy/k8s/app.yaml | k apply -f -
if ! k rollout status deployment/web --timeout=180s; then
  # Show why, so you (or Claude) can fix it: what the app printed, and what Kubernetes says.
  echo "::error::Your app didn't start. Below: the last lines it printed, then the cluster's notes."
  echo "::group::What your app printed"
  k logs deployment/web --tail=40 --all-containers 2>&1 || true
  echo "::endgroup::"
  echo "::group::What Kubernetes says"
  k get events --sort-by=.lastTimestamp 2>&1 | tail -n 15 || true
  echo "::endgroup::"
  exit 1
fi
