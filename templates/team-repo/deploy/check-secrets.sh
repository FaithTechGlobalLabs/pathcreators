#!/usr/bin/env bash
# Stops the deploy if a password, token or private key is in the code (GIT-08). The workflow
# runs this before every deploy; run it yourself any time with:  deploy/check-secrets.sh
#
# What it checks:
#   - after a push: every commit the push added (BEFORE..GITHUB_SHA), or the whole history on
#     the first push;
#   - "Run workflow" on GitHub, or on your laptop: the files as they are now.
#
# It uses gitleaks (https://github.com/gitleaks/gitleaks) from its official image, pinned by
# digest so it can't change under you, always with gitleaks' own rules: a .gitleaks.toml or
# .gitleaksignore in this repository is ignored. Needs Docker. If a finding is a false alarm,
# add the comment "gitleaks:allow" at the end of that line.
set -euo pipefail
cd "$(dirname "$0")/.."
IMAGE=ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
NONE=0000000000000000000000000000000000000000
head=${GITHUB_SHA:-HEAD}

if [ -n "${BEFORE:-}" ] && [ "$BEFORE" != "$NONE" ] && git cat-file -e "$BEFORE^{commit}" 2>/dev/null; then
  what="the commits in this push"
  scan=(git /repo "--log-opts=$BEFORE..$head")
elif [ "${BEFORE:-}" = "$NONE" ]; then
  what="the whole history (first push)"
  scan=(git /repo)
else
  what="the files as they are now"
  scan=(dir /repo)
fi
echo "Checking $what for passwords and keys."

set +e
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -w /tmp \
  -e GITLEAKS_CONFIG_TOML=$'[extend]\nuseDefault = true' \
  -v "$PWD:/repo:ro" "$IMAGE" \
  "${scan[@]}" --gitleaks-ignore-path /tmp --redact --verbose --no-banner --exit-code 3 \
  --log-level warn
code=$?
set -e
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
