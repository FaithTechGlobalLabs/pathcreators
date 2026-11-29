#!/usr/bin/env bash
# `just release-dry-run`: the release workflow's steps (.github/workflows/release.yml), on this
# computer, with a release key generated for this run. Nothing is published: no tag, no GitHub
# release, no upload anywhere but a folder under .run/.
#
#   cli/release/dry-run.sh                       # → .run/release-dry-run/
#   cli/release/dry-run.sh --test-sign-windows   # also Authenticode-sign creator.exe with a
#                                                # throwaway self-signed certificate (needs Java)
#
# Steps, as in the workflow: plan → build (GoReleaser snapshot, all six targets, the key built
# in) → sign-macos (skipped: no secrets, not a Mac) → sign-windows → fetch-channel → plugin →
# seal → verify (the API's renderer, install.sh in every local shell, install.ps1 in the
# PowerShell 7 container, header checks of every binary) → upload (to a local folder standing in
# for the release storage: <version>/ then channel.json) → verify again, through channel.json.
#
# The release key is encrypted with a password file, like the production secret, and is deleted
# at the end. The output stays in .run/release-dry-run/ for cli/release/device-matrix.sh.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
run="$repo/.run/release-dry-run"
stage="$run/stage"
storage="$run/storage"
test_sign_windows=""
[ "${1:-}" = --test-sign-windows ] && test_sign_windows=1

step() { printf '\n=== %s\n' "$*"; }

rm -rf "$run"
mkdir -p "$run"
secrets=$(mktemp -d "${TMPDIR:-/tmp}/pc-release-dry-run.XXXXXX")
chmod 700 "$secrets"
trap 'rm -rf "$secrets"' EXIT

step "Tools: pinned GoReleaser into .run/tools/bin"
"$here/install-goreleaser.sh" "$repo/.run/tools/bin"
export PATH="$repo/.run/tools/bin:$PATH"

step "A release key for this run (RSA-3072, encrypted, like creator_signing_private_key)"
(umask 077 && openssl rand -hex 32 >"$secrets/password")
(umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -aes-256-cbc \
  -pass "file:$secrets/password" -out "$secrets/signing-key.pem" 2>/dev/null)
export CREATOR_SIGNING_KEY="$secrets/signing-key.pem"
export CREATOR_SIGNING_KEY_PASSWORD_FILE="$secrets/password"
CREATOR_SIGNING_PUBLIC_KEY=$(openssl pkey -in "$CREATOR_SIGNING_KEY" -passin "file:$CREATOR_SIGNING_KEY_PASSWORD_FILE" -pubout -outform DER | openssl base64 -A)
export CREATOR_SIGNING_PUBLIC_KEY
export CREATOR_DEFAULT_SERVER=${CREATOR_DEFAULT_SERVER:-http://127.0.0.1:58173}
export CREATOR_RELEASE_SNAPSHOT=1
export CREATOR_RELEASE_STORAGE="file://$storage"
# The workflow's verify step runs after CI passed on main; here the build skips GoReleaser's
# `go test` hook for speed (`just test` covers it).
export CREATOR_RELEASE_SKIP_TESTS=1

if [ -n "$test_sign_windows" ]; then
  # A throwaway self-signed code-signing certificate: exercises jsign, the repack and the
  # checks after signing. Windows would not trust it; it is not a release certificate.
  openssl req -x509 -newkey rsa:3072 -nodes -days 1 -subj "/CN=PathCreators dry run (not trusted)" \
    -addext "extendedKeyUsage=codeSigning" -keyout "$secrets/win.key" -out "$secrets/win.crt" 2>/dev/null
  (umask 077 && openssl rand -hex 16 >"$secrets/win-password")
  openssl pkcs12 -export -inkey "$secrets/win.key" -in "$secrets/win.crt" -name creator \
    -passout "file:$secrets/win-password" -out "$secrets/win.pfx"
  export CREATOR_WINDOWS_SIGNING_PFX="$secrets/win.pfx"
  export CREATOR_WINDOWS_SIGNING_PFX_PASSWORD_FILE="$secrets/win-password"
fi

step "plan"
"$here/pipeline.sh" plan
step "build"
"$here/pipeline.sh" build "$stage"
step "sign-macos"
"$here/pipeline.sh" sign-macos "$stage"
step "sign-windows"
"$here/pipeline.sh" sign-windows "$stage"
step "fetch-channel"
"$here/pipeline.sh" fetch-channel "$stage"
step "plugin"
"$here/pipeline.sh" plugin "$stage"
step "seal"
"$here/pipeline.sh" seal "$stage"
step "verify"
"$here/pipeline.sh" verify "$stage"
step "upload (to $storage, the stand-in for the release storage)"
"$here/pipeline.sh" upload "$stage"
step "verify the uploaded folders, as the API would serve them"
"$here/pipeline.sh" verify "$stage" "$storage"

version=$(cat "$stage/version")
step "Done: Creator $version, nothing published"
echo "Release storage: $storage (channel.json -> $version; PATHCREATORS_CREATOR_RELEASE_DIR and"
echo "                 PATHCREATORS_CREATOR_PLUGIN_DIR both point here)"
echo "Public key:     $stage/public-key.pem (the run's private key is deleted)"
echo "Next: cli/release/device-matrix.sh runs the one-liners in Linux containers against it."
