#!/usr/bin/env bash
# Puts the app live. .github/workflows/deploy.yml runs this on every push to main; you don't
# need to run it yourself.
#
# It reads (PathCreators sets these when it creates the repository; nothing is committed):
#   PC_KUBECONFIG   secret of the "live" environment (main only): your team's own namespace, nothing else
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
# The pods of the version just applied (not the one still serving).
new_pods() {
  local revision hash
  revision=$(k get deployment web -o jsonpath='{.metadata.annotations.deployment\.kubernetes\.io/revision}')
  hash=$(k get replicasets -l app.kubernetes.io/name=web -o \
    jsonpath="{range .items[?(@.metadata.annotations.deployment\.kubernetes\.io/revision==\"$revision\")]}{.metadata.labels.pod-template-hash}{end}")
  [ -n "$hash" ] && k get pods -l "app.kubernetes.io/name=web,pod-template-hash=$hash" -o name
}

# True while the new version's database migration is failing now: its latest attempt ended
# with an error, or Kubernetes is waiting before trying it again. (An attempt that failed and
# was then retried successfully doesn't count.)
migration_failed() {
  local pod state
  for pod in $(new_pods); do
    state=$(k get "$pod" -o jsonpath='{range .status.initContainerStatuses[?(@.name=="migrate")]}{.state.terminated.exitCode}/{.state.waiting.reason}{end}')
    case "$state" in
      /CrashLoopBackOff | [1-9]*/*) failed_pod=$pod && return 0 ;;
    esac
  done
  return 1
}

# Wait for the new version (up to 5 minutes: a migration may take up to 2, plus waiting for
# another deploy's), but stop at once if its migration failed: retrying wouldn't help.
failed_pod=
deadline=$((SECONDS + 300))
until k rollout status deployment/web --timeout=10s >/dev/null 2>&1; do
  if migration_failed; then
    echo "::error::A database migration failed, so the new version didn't start. Your previous version is still live."
    echo "::group::What the migration printed"
    logs=$(k logs "$failed_pod" -c migrate --tail=40 2>/dev/null || true)
    [ -n "$logs" ] || logs=$(k logs "$failed_pod" -c migrate --previous --tail=40 2>&1 || true)
    printf '%s\n' "$logs"
    echo "::endgroup::"
    # Put the Deployment back on the previous version, so the failing one stops retrying.
    if k rollout undo deployment/web >/dev/null 2>&1; then
      echo "Rolled back to the previous version."
    fi
    # What to do depends on what the migration said (deploy/migration-advice.sh).
    printf '%s\n' "$logs" | deploy/migration-advice.sh
    exit 1
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    # Show why, so you (or Claude) can fix it: what the app printed, and what Kubernetes says.
    echo "::error::Your app didn't start. Below: the last lines it printed, then the cluster's notes."
    echo "::group::What your app printed"
    for pod in $(new_pods); do k logs "$pod" --tail=40 --all-containers 2>&1 || true; done
    echo "::endgroup::"
    echo "::group::What Kubernetes says"
    k get events --sort-by=.lastTimestamp 2>&1 | tail -n 15 || true
    echo "::endgroup::"
    exit 1
  fi
done
k rollout status deployment/web --timeout=10s

# The database couldn't be reached when the new version started, so its migrations weren't
# checked (app/migrate.py starts the app anyway). Say so where the team looks.
for pod in $(new_pods); do
  if k logs "$pod" -c migrate 2>/dev/null | grep -q "MIGRATIONS NOT CHECKED"; then
    echo "::warning::Your app is live, but it couldn't reach its database, so any new files in migrations/ have not run yet. Once the database is back, deploy again (Actions, Run workflow)."
  fi
done
