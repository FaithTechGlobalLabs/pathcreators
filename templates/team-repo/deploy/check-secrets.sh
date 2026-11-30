#!/usr/bin/env bash
# Stops the deploy if a password, token or private key is in the code (GIT-08). The workflow
# runs this before every deploy; run it yourself any time with:  deploy/check-secrets.sh
#
# What it checks:
#   - in a deploy: every commit since the last one this check looked at, then the files as
#     they are now. Where the last check stopped is kept in your team's namespace (the
#     ConfigMap "web-secret-scan", written with PC_KUBECONFIG), so no commit is skipped even
#     when GitHub skips a queued run because a newer push came in. With no record yet (the
#     first deploy, or the history was rewritten), the whole history;
#   - without PC_KUBECONFIG (on your laptop): after a push, the commits it added
#     (BEFORE..GITHUB_SHA, or the whole history on the first push); otherwise the files as
#     they are now.
#
# A check that finds something is recorded too: the next push is checked from there, plus the
# files as they are now. So taking a secret out of the files lets you deploy again (it stays
# in the history, which is why whoever made it must replace it), and leaving it in doesn't.
#
# It uses gitleaks (https://github.com/gitleaks/gitleaks) from its official image, pinned by
# digest so it can't change under you, always with gitleaks' own rules: a .gitleaks.toml or
# .gitleaksignore in this repository is ignored. Needs Docker. If a finding is a false alarm,
# add the comment "gitleaks:allow" at the end of that line.
set -euo pipefail
cd "$(dirname "$0")/.."
IMAGE=ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
NONE=0000000000000000000000000000000000000000
RECORD=web-secret-scan
head=${GITHUB_SHA:-HEAD}

# kubectl with the deploy's access, read straight from the variable (never written to disk).
k() { kubectl --kubeconfig <(printf '%s' "$PC_KUBECONFIG") "$@"; }
is_commit() { [ -n "$1" ] && git cat-file -e "$1^{commit}" 2>/dev/null; }

scans=()
if [ -n "${PC_KUBECONFIG:-}" ]; then
  last=$(k get configmap "$RECORD" -o 'jsonpath={.data.commit}' 2>/dev/null || true)
  head_sha=$(git rev-parse "$head^{commit}")
  if is_commit "$last" && git merge-base --is-ancestor "$last" "$head_sha"; then
    if [ "$last" != "$head_sha" ]; then
      what="the commits since the last check (${last:0:7}..${head_sha:0:7}), then the files as they are now"
      scans+=("git /repo --log-opts=$last..$head_sha")
    else
      what="the files as they are now (no new commits since the last check)"
    fi
  else
    what="the whole history (no earlier check recorded), then the files as they are now"
    scans+=("git /repo")
  fi
  scans+=("dir /repo")
elif [ -n "${BEFORE:-}" ] && [ "$BEFORE" != "$NONE" ] && is_commit "$BEFORE"; then
  what="the commits in this push"
  scans+=("git /repo --log-opts=$BEFORE..$head")
elif [ "${BEFORE:-}" = "$NONE" ]; then
  what="the whole history (first push)"
  scans+=("git /repo")
else
  what="the files as they are now"
  scans+=("dir /repo")
fi
echo "Checking $what for passwords and keys."

code=0
for scan in "${scans[@]}"; do
  read -r -a args <<<"$scan"
  set +e
  # safe.directory: Docker Desktop (macOS, Windows) shows the mounted folder as root's, so
  # git in the container would refuse the repository as "dubious ownership", and gitleaks
  # would then report no leaks having scanned nothing.
  docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -w /tmp \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/repo \
    -e GITLEAKS_CONFIG_TOML=$'[extend]\nuseDefault = true' \
    -v "$PWD:/repo:ro" "$IMAGE" \
    "${args[@]}" --gitleaks-ignore-path /tmp --redact --verbose --no-banner --exit-code 3 \
    --log-level warn
  one=$?
  set -e
  case $one in
    0) ;;
    3) [ "$code" -ne 0 ] || code=3 ;;
    *) code=$one && break ;;
  esac
done

# Record where this check stopped, whatever it found (but not if it couldn't run).
if [ -n "${PC_KUBECONFIG:-}" ] && { [ "$code" -eq 0 ] || [ "$code" -eq 3 ]; }; then
  printf 'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: %s\n  labels: { app.kubernetes.io/name: web }\ndata:\n  commit: "%s"\n' \
    "$RECORD" "$head_sha" | k apply -f - >/dev/null 2>&1 ||
    echo "::warning::Couldn't record this check, so the next deploy checks more commits than it needs to."
fi

case $code in
  0) echo "No passwords or keys found in the code." ;;
  3)
    echo "::error::A password, token or key is in your code (see above; the value is hidden)."
    echo "Take it out of the file, keep it somewhere safe instead (ask your event manager),"
    echo "and treat it as public: whoever made it should replace it with a new one, because"
    echo "it stays in your repository's history even after you delete it."
    exit 1
    ;;
  *)
    echo "::error::The secret check couldn't run (exit code $code). Try the run again."
    exit 1
    ;;
esac
