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
builder=${CREATOR_RELEASE_BUILDER:-goreleaser}
targets="darwin/amd64 darwin/arm64 linux/amd64 linux/arm64 windows/amd64 windows/arm64"
export CREATOR_DEFAULT_SERVER=${CREATOR_DEFAULT_SERVER:-http://127.0.0.1:58173}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}

cd "$cli"
command -v openssl >/dev/null 2>&1 || { echo "openssl is needed to sign the release." >&2; exit 1; }
signing_key=${CREATOR_SIGNING_KEY:-$key_dir/signing-key.pem}
passin=()
if [ -n "${CREATOR_SIGNING_KEY_PASSWORD_FILE:-}" ]; then passin=(-passin "file:$CREATOR_SIGNING_KEY_PASSWORD_FILE"); fi
if [ -z "${CREATOR_SIGNING_KEY:-}" ] && [ ! -f "$signing_key" ]; then
  mkdir -p "$key_dir" && chmod 700 "$key_dir"
  (umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$signing_key" 2>/dev/null)
  echo "Made a development signing key in $key_dir (git-ignored; never commit it)."
fi
public_pem=$(mktemp)
trap 'rm -f "$public_pem"' EXIT
openssl pkey -in "$signing_key" "${passin[@]+"${passin[@]}"}" -pubout -out "$public_pem"
# Built into creator (release.SigningKey): "creator update" and the FaithTech plugin check
# downloads against it, and refuse without it (E06.S6).
public_key=$(openssl pkey -pubin -in "$public_pem" -outform DER | openssl base64 -A)
export CREATOR_SIGNING_PUBLIC_KEY=$public_key

case $builder in
  goreleaser)
    if ! command -v goreleaser >/dev/null 2>&1; then
      echo "GoReleaser is not installed. Install it (https://goreleaser.com/install/), or run with" >&2
      echo "CREATOR_RELEASE_BUILDER=go for plain cross-compiles." >&2
      exit 1
    fi
    skip=()
    if [ -n "${CREATOR_RELEASE_SKIP_TESTS:-}" ]; then skip=(--skip=before); fi
    goreleaser release --snapshot --clean "${skip[@]+"${skip[@]}"}"
    version=$(sed -n 's/.*"version":"\([^"]*\)".*/\1/p' dist/metadata.json)
    ;;
  go)
    rm -rf dist && mkdir -p dist
    version="$(git describe --tags --always --dirty 2>/dev/null || echo 0.0.0-dev)"
    pkg=github.com/faithtech/pathcreators/cli/internal
    for target in $targets; do
      os=${target%/*} arch=${target#*/} ext=""
      [ "$os" = windows ] && ext=.exe
      mkdir -p "dist/creator_${os}_${arch}_go"
      CGO_ENABLED=0 GOOS=$os GOARCH=$arch go build -trimpath \
        -ldflags "-s -w -X $pkg/version.Version=$version -X $pkg/config.DefaultServer=$CREATOR_DEFAULT_SERVER -X $pkg/release.SigningKey=$CREATOR_SIGNING_PUBLIC_KEY" \
        -o "dist/creator_${os}_${arch}_go/creator$ext" .
    done
    ;;
  *)
    echo "Unknown CREATOR_RELEASE_BUILDER: $builder" >&2
    exit 1
    ;;
esac

rm -rf "$out"
mkdir -p "$out"
for target in $targets; do
  os=${target%/*} arch=${target#*/} ext=""
  [ "$os" = windows ] && ext=.exe
  built=$(ls -d dist/creator_"${os}"_"${arch}"_*/ | head -n 1)
  cp "${built}creator$ext" "$out/creator_${os}_${arch}$ext"
done
cp dist/creator_*_*_*.tar.gz dist/creator_*_*_*.zip "$out/" 2>/dev/null || true
# The version line is signed with the sums, so an old release can't pass as this one.
(cd "$out" && { printf 'version %s\n' "$version"; sha256 creator_*; } >SHA256SUMS)
if [ -f dist/checksums.txt ]; then
  # Every file we serve must be byte-for-byte what GoReleaser built and checksummed.
  while read -r sum name; do
    [ "$sum" = version ] && continue
    grep -qxF "$sum  $name" dist/checksums.txt || { echo "Checksum mismatch for $name" >&2; exit 1; }
  done <"$out/SHA256SUMS"
fi

openssl dgst -sha256 -sign "$signing_key" "${passin[@]+"${passin[@]}"}" -out "$out/SHA256SUMS.sig" "$out/SHA256SUMS"
openssl dgst -sha256 -verify "$public_pem" -signature "$out/SHA256SUMS.sig" "$out/SHA256SUMS" >/dev/null
cp release/install.sh release/install.ps1 "$out/"

echo ""
echo "Creator $version: signed release in $out"
echo "Start the API with:"
echo "  export PATHCREATORS_CREATOR_RELEASE_DIR=$out"
echo "  export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=$public_key"
