#!/usr/bin/env bash
# Build a local, signed Creator release for the PathCreators download endpoint (E06.S1).
#
#   cli/release/build-local.sh [out-dir]        # default: .run/creator-release
#
# 1. GoReleaser builds all six OS/CPU targets as a snapshot (nothing is published).
# 2. The bare binaries (creator_<os>_<arch>[.exe]) and the archives are copied to out-dir,
#    and SHA256SUMS is written for them: a "version <v>" line, then sha256sum lines, checked
#    against GoReleaser's own checksums.
# 3. SHA256SUMS is signed with RSA-3072 / SHA-256 / PKCS#1 v1.5 (openssl dgst -sha256 -sign).
#    Without CREATOR_SIGNING_KEY, a DEVELOPMENT key is made on the first run in
#    .run/creator-release-key/ (git-ignored; never commit or ship it). The signature is then
#    checked exactly as install.sh checks it.
# 4. install.sh and install.ps1 are added.
#
# Steps 1-3 are cli/release/pipeline.sh build + seal, which the release workflow also runs.
# Then start the API with the settings this prints (cli/release/README.md has the production
# steps).
#
# The signing key's public half is built into creator (release.SigningKey).
#
# Environment: CREATOR_DEFAULT_SERVER (the address built into creator), CREATOR_SIGNING_KEY (a
# PEM private key; CREATOR_SIGNING_KEY_PASSWORD_FILE if it is encrypted), CREATOR_RELEASE_KEY_DIR,
# CREATOR_RELEASE_BUILDER=goreleaser|go (go: plain cross-compiles, if GoReleaser is missing),
# CREATOR_RELEASE_SKIP_TESTS=1 (don't let GoReleaser run go test first).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
cli=$(dirname "$here")
repo=$(dirname "$cli")
out=${1:-$repo/.run/creator-release}
key_dir=${CREATOR_RELEASE_KEY_DIR:-$repo/.run/creator-release-key}
export CREATOR_DEFAULT_SERVER=${CREATOR_DEFAULT_SERVER:-http://127.0.0.1:58173}

command -v openssl >/dev/null 2>&1 || { echo "openssl is needed to sign the release." >&2; exit 1; }
signing_key=${CREATOR_SIGNING_KEY:-$key_dir/signing-key.pem}
passin=()
if [ -n "${CREATOR_SIGNING_KEY_PASSWORD_FILE:-}" ]; then passin=(-passin "file:$CREATOR_SIGNING_KEY_PASSWORD_FILE"); fi
if [ -z "${CREATOR_SIGNING_KEY:-}" ] && [ ! -f "$signing_key" ]; then
  mkdir -p "$key_dir" && chmod 700 "$key_dir"
  (umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$signing_key" 2>/dev/null)
  echo "Made a development signing key in $key_dir (git-ignored; never commit it)."
fi
export CREATOR_SIGNING_KEY=$signing_key
# Built into creator (release.SigningKey): "creator update" and the FaithTech plugin check
# downloads against it, and refuse without it (E06.S6).
public_key=$(openssl pkey -in "$signing_key" "${passin[@]+"${passin[@]}"}" -pubout -outform DER | openssl base64 -A)
export CREATOR_SIGNING_PUBLIC_KEY=$public_key

# The same build and seal steps as the release workflow (cli/release/pipeline.sh).
stage=$(mktemp -d "${TMPDIR:-/tmp}/creator-release-stage.XXXXXX")
trap 'rm -rf "$stage"' EXIT
"$here/pipeline.sh" build "$stage/s"
"$here/pipeline.sh" seal "$stage/s"
version=$(cat "$stage/s/version")
rm -rf "$out"
mkdir -p "$(dirname "$out")"
mv "$stage/s/creator" "$out"

echo ""
echo "Creator $version: signed release in $out"
echo "Start the API with:"
echo "  export PATHCREATORS_CREATOR_RELEASE_DIR=$out"
echo "  export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=$public_key"
