#!/usr/bin/env bash
# The Creator release pipeline, one step per subcommand (E14.S4). The release workflow
# (.github/workflows/release.yml) and `just release-dry-run` run the same steps in this order:
#
#   pipeline.sh plan                         which optional steps have their secrets
#   pipeline.sh build <stage>                GoReleaser: six OS/CPU targets, public key built in
#   pipeline.sh sign-macos <stage>           codesign + notarytool (macOS, optional)
#   pipeline.sh sign-windows <stage>         Authenticode with jsign (optional)
#   pipeline.sh fetch-channel <stage> [dst]  the live plugin channel, so older bundles stay
#   pipeline.sh plugin <stage>               package and sign the FaithTech plugin
#   pipeline.sh seal <stage>                 SHA256SUMS with a signed version line, RSA-3072
#   pipeline.sh verify <stage> [storage-root] signatures, the server's renderer, the installers
#   pipeline.sh upload <stage> [dst]         to the release storage the API serves (go-live)
#
# <stage> holds creator/ (the release folder), plugin/ (the plugin channel), version and
# public-key.pem (the key built into creator). Nothing here publishes to GitHub or pushes tags.
#
# The release storage holds one folder per version, <v>/creator/ and <v>/plugin/, and
# channel.json ({"version": "<v>"}), written last: the API serves what it points at (or the
# pinned version), so a failed upload leaves the previous version served, and one pointer write
# switches Creator and the plugin together. cli/release/README.md has the go-live settings.
#
# Environment. Secrets reach tools through files, stdin or the environment, never as command
# arguments (a process list on the runner would show them):
#   CREATOR_SIGNING_PUBLIC_KEY          base64 DER public key built into creator (build)
#   CREATOR_SIGNING_KEY                 PEM private key file (plugin, seal)
#   CREATOR_SIGNING_KEY_PASSWORD_FILE   its password, if encrypted
#   CREATOR_DEFAULT_SERVER              address built into creator; https:// for a real release
#   CREATOR_RELEASE_SNAPSHOT            1 (default): snapshot version; 0: the git tag's version
#   CREATOR_RELEASE_BUILDER             goreleaser (default) | go (plain cross-compiles)
#   CREATOR_RELEASE_SKIP_TESTS          1: don't let GoReleaser run go test first
#   CREATOR_RELEASE_STORAGE             file:///dir or s3://bucket/prefix (upload, fetch-channel)
#   CREATOR_RELEASE_S3_ENDPOINT         e.g. https://fra1.digitaloceanspaces.com (s3:// only)
#   CREATOR_MACOS_SIGNING               true: macOS signing must run (the workflow's switch)
#   macOS signing: APPLE_TEAM_ID, APPLE_DEVELOPER_ID_CERT_P12 (base64), APPLE_DEVELOPER_ID_CERT_PASSWORD,
#     APPLE_NOTARY_API_KEY_ID, APPLE_NOTARY_API_ISSUER_ID, APPLE_NOTARY_API_KEY_P8 (base64)
#   Windows signing: AZURE_ARTIFACT_SIGNING_{TENANT_ID,CLIENT_ID,CLIENT_SECRET,ENDPOINT,ACCOUNT,PROFILE},
#     or CREATOR_WINDOWS_SIGNING_PFX + CREATOR_WINDOWS_SIGNING_PFX_PASSWORD_FILE (a PKCS#12 file;
#     the dry run uses one with a throwaway self-signed certificate)
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
cli=$(dirname "$here")
repo=$(dirname "$cli")
targets="darwin/amd64 darwin/arm64 linux/amd64 linux/arm64 windows/amd64 windows/arm64"
JSIGN_VERSION=7.6
JSIGN_SHA256=6cf58aa080e7ff82656f320cff8d4a3bff30408df8766806dcba3740dd839fa5
BUNDLE_ID=org.faithtech.pathcreators.creator

say() { printf '%s\n' "$*"; }
die() {
  if [ -n "${GITHUB_ACTIONS:-}" ]; then printf '::error::%s\n' "$*"; else printf 'pipeline: %s\n' "$*" >&2; fi
  exit 1
}
notice() {
  if [ -n "${GITHUB_ACTIONS:-}" ]; then printf '::notice title=%s::%s\n' "$1" "$2"; else printf 'NOTICE (%s): %s\n' "$1" "$2"; fi
}
sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}
need_stage() {
  [ -n "${1:-}" ] || die "missing <stage> directory"
}
passin_args() {
  if [ -n "${CREATOR_SIGNING_KEY_PASSWORD_FILE:-}" ]; then printf '%s\n' "-passin" "file:$CREATOR_SIGNING_KEY_PASSWORD_FILE"; fi
}

# Whether a variable is set. `plan` gets presence booleans from the workflow
# (`${{ secrets.X != '' }}`), not the secrets, so "false" counts as unset.
present() { [ -n "${!1:-}" ] && [ "${!1}" != false ]; }

# All of a group of variables, or none: a half-configured signing step is an error, not a skip.
have_all() {
  local set=0 unset=0 name
  for name in "$@"; do
    if present "$name"; then set=$((set + 1)); else unset=$((unset + 1)); fi
  done
  if [ "$set" -gt 0 ] && [ "$unset" -gt 0 ]; then
    local missing=""
    for name in "$@"; do present "$name" || missing="$missing $name"; done
    die "signing is half configured; missing:$missing"
  fi
  [ "$unset" -eq 0 ]
}
# Sets MACOS_SIGNING (true|false) and WINDOWS_MODE (artifact-signing|pkcs12|none). Called
# directly, never inside $( ), so a half-configured group stops the pipeline with a visible error.
detect_signing() {
  MACOS_SIGNING=false
  if have_all APPLE_TEAM_ID APPLE_DEVELOPER_ID_CERT_P12 APPLE_DEVELOPER_ID_CERT_PASSWORD \
    APPLE_NOTARY_API_KEY_ID APPLE_NOTARY_API_ISSUER_ID APPLE_NOTARY_API_KEY_P8; then
    MACOS_SIGNING=true
  fi
  WINDOWS_MODE=none
  if have_all AZURE_ARTIFACT_SIGNING_TENANT_ID AZURE_ARTIFACT_SIGNING_CLIENT_ID AZURE_ARTIFACT_SIGNING_CLIENT_SECRET \
    AZURE_ARTIFACT_SIGNING_ENDPOINT AZURE_ARTIFACT_SIGNING_ACCOUNT AZURE_ARTIFACT_SIGNING_PROFILE; then
    WINDOWS_MODE=artifact-signing
  elif have_all CREATOR_WINDOWS_SIGNING_PFX CREATOR_WINDOWS_SIGNING_PFX_PASSWORD_FILE; then
    WINDOWS_MODE=pkcs12
  fi
}

cmd_plan() {
  local windows=false upload=false
  detect_signing
  # The macOS job is switched on by the CREATOR_MACOS_SIGNING variable (it runs before the
  # secrets are visible); the switch and the secrets must agree.
  if [ "${CREATOR_MACOS_SIGNING:-}" = true ] && [ "$MACOS_SIGNING" = false ]; then
    die "CREATOR_MACOS_SIGNING is true but the Apple signing secrets are missing"
  fi
  if [ "${CREATOR_MACOS_SIGNING:-}" != true ] && [ "$MACOS_SIGNING" = true ]; then
    die "the Apple signing secrets are set but CREATOR_MACOS_SIGNING is not true: the darwin binaries would ship unsigned"
  fi
  if [ "$MACOS_SIGNING" = false ]; then
    notice "macOS signing skipped" "No Apple Developer ID secrets: the darwin binaries ship with the Go linker's ad-hoc signature (the scripted install doesn't need more; docs/vendor/code-signing.md)."
  fi
  if [ "$WINDOWS_MODE" != none ]; then windows=true; else
    notice "Windows signing skipped" "No Artifact Signing or certificate secrets: creator.exe ships unsigned (the scripted install doesn't need it; docs/vendor/code-signing.md)."
  fi
  if [ -n "${CREATOR_RELEASE_STORAGE:-}" ]; then upload=true; else
    notice "Upload skipped" "CREATOR_RELEASE_STORAGE is not set: the signed release stays a workflow artifact (go-live: set the release storage)."
  fi
  local out=${GITHUB_OUTPUT:-/dev/stdout}
  { echo "macos_signing=$MACOS_SIGNING"; echo "windows_signing=$windows"; echo "upload=$upload"; } >>"$out"
}

# Sets PUBLIC_KEY_B64: the public key built into creator, base64 DER on one line. Refuses
# anything but RSA-3072+.
load_public_key() {
  [ -n "${CREATOR_SIGNING_PUBLIC_KEY:-}" ] || die "CREATOR_SIGNING_PUBLIC_KEY (base64 DER) is not set: a release binary without it refuses updates and plugin downloads"
  local key bits
  key=$(printf '%s' "$CREATOR_SIGNING_PUBLIC_KEY" | tr -d ' \r\n')
  bits=$(printf '%s' "$key" | openssl base64 -d -A | openssl pkey -pubin -inform DER -noout -text 2>/dev/null |
    sed -n 's/.*Public-Key: (\([0-9]*\) bit).*/\1/p')
  [ -n "$bits" ] || die "CREATOR_SIGNING_PUBLIC_KEY is not a base64 DER public key"
  [ "$bits" -ge 3072 ] || die "the signing key has $bits bits; the server refuses keys under 3072"
  PUBLIC_KEY_B64=$key
}

# A real release (snapshot 0) must not carry a development version: Creator treats "dev" and
# "…-dev" as a development build (config.DevBuild), which lifts its trusted-server checks.
refuse_dev_version() {
  local version=$1 snapshot=$2
  [ "$snapshot" = 0 ] || return 0
  case $version in
    dev | *-dev) die "a real release can't be version $version: Creator treats -dev versions as development builds. Tag the commit (vX.Y.Z) and build from a checkout with its tags" ;;
  esac
}

cmd_build() {
  local stage=$1 builder=${CREATOR_RELEASE_BUILDER:-goreleaser} snapshot=${CREATOR_RELEASE_SNAPSHOT:-1} version key
  need_stage "$stage"
  command -v openssl >/dev/null 2>&1 || die "openssl is needed"
  load_public_key
  key=$PUBLIC_KEY_B64
  export CREATOR_SIGNING_PUBLIC_KEY=$key
  export CREATOR_DEFAULT_SERVER=${CREATOR_DEFAULT_SERVER:-http://127.0.0.1:58173}
  if [ "$snapshot" = 0 ]; then
    case $CREATOR_DEFAULT_SERVER in
      https://*) ;;
      *) die "a real release must build in an https:// server address (CREATOR_DEFAULT_SERVER=$CREATOR_DEFAULT_SERVER)" ;;
    esac
  fi
  cd "$cli"
  case $builder in
    goreleaser)
      command -v goreleaser >/dev/null 2>&1 || die "GoReleaser is not installed (cli/release/install-goreleaser.sh)"
      local args=(release --clean)
      [ "$snapshot" = 0 ] || args+=(--snapshot)
      [ -z "${CREATOR_RELEASE_SKIP_TESTS:-}" ] || args+=(--skip=before)
      # release.disable is true in .goreleaser.yaml: this builds, archives and checksums only.
      goreleaser "${args[@]}"
      version=$(sed -n 's/.*"version":"\([^"]*\)".*/\1/p' dist/metadata.json)
      ;;
    go)
      rm -rf dist && mkdir -p dist
      version="$(git describe --tags --always --dirty 2>/dev/null || echo 0.0.0-dev)"
      refuse_dev_version "$version" "$snapshot"
      local pkg=github.com/estephanbe/pathcreators/cli/internal target os arch ext
      for target in $targets; do
        os=${target%/*} arch=${target#*/} ext=""
        [ "$os" = windows ] && ext=.exe
        mkdir -p "dist/creator_${os}_${arch}_go"
        CGO_ENABLED=0 GOOS=$os GOARCH=$arch go build -trimpath \
          -ldflags "-s -w -X $pkg/version.Version=$version -X $pkg/config.DefaultServer=$CREATOR_DEFAULT_SERVER -X $pkg/release.SigningKey=$CREATOR_SIGNING_PUBLIC_KEY" \
          -o "dist/creator_${os}_${arch}_go/creator$ext" .
      done
      ;;
    *) die "unknown CREATOR_RELEASE_BUILDER: $builder" ;;
  esac
  [ -n "$version" ] || die "could not read the version GoReleaser built"
  refuse_dev_version "$version" "$snapshot"

  rm -rf "$stage"
  mkdir -p "$stage/creator"
  local target os arch ext built
  for target in $targets; do
    os=${target%/*} arch=${target#*/} ext=""
    [ "$os" = windows ] && ext=.exe
    # shellcheck disable=SC2012 # GoReleaser's own folder names
    built=$(ls -d dist/creator_"${os}"_"${arch}"_*/ | head -n 1)
    cp "${built}creator$ext" "$stage/creator/creator_${os}_${arch}$ext"
  done
  cp dist/creator_*_*_*.tar.gz dist/creator_*_*_*.zip "$stage/creator/" 2>/dev/null || true
  if [ -f dist/checksums.txt ]; then
    # Every file we ship must be byte-for-byte what GoReleaser built and checksummed.
    local sum name
    (cd "$stage/creator" && sha256 creator_*) | while read -r sum name; do
      grep -qxF "$sum  $name" dist/checksums.txt || die "checksum mismatch for $name"
    done
  fi
  printf '%s\n' "$version" >"$stage/version"
  printf '%s' "$key" | openssl base64 -d -A | openssl pkey -pubin -inform DER -out "$stage/public-key.pem"
  say "Built Creator $version for $(echo "$targets" | wc -w | tr -d ' ') targets in $stage/creator"
}

# Re-make an archive after its binary was signed, so the archive and the bare binary match.
repack() {
  local stage=$1 os=$2 arch=$3 version tmp
  version=$(cat "$stage/version")
  tmp=$(mktemp -d)
  case $os in
    windows)
      cp "$stage/creator/creator_windows_$arch.exe" "$tmp/creator.exe"
      rm -f "$stage/creator/creator_${version}_windows_$arch.zip"
      (cd "$tmp" && zip -q -X "$stage/creator/creator_${version}_windows_$arch.zip" creator.exe)
      ;;
    *)
      cp "$stage/creator/creator_${os}_$arch" "$tmp/creator"
      chmod 755 "$tmp/creator"
      (cd "$tmp" && COPYFILE_DISABLE=1 tar -czf "$stage/creator/creator_${version}_${os}_$arch.tar.gz" creator)
      ;;
  esac
  rm -rf "$tmp"
}

cmd_sign_macos() {
  local stage=$1
  need_stage "$stage"
  detect_signing
  if [ "$MACOS_SIGNING" = false ]; then
    [ "${CREATOR_MACOS_SIGNING:-}" != true ] || die "CREATOR_MACOS_SIGNING is true but the Apple signing secrets are missing"
    notice "macOS signing skipped" "No Apple Developer ID secrets; darwin binaries keep the Go linker's ad-hoc signature."
    return 0
  fi
  [ "$(uname -s)" = Darwin ] || die "macOS signing and notarisation run on macOS (codesign, notarytool)"
  local tmp keychain identity f arch
  tmp=$(mktemp -d)
  chmod 700 "$tmp"
  keychain="$tmp/pc-release.keychain-db"
  # shellcheck disable=SC2064
  trap "security delete-keychain '$keychain' >/dev/null 2>&1 || true; rm -rf '$tmp'" EXIT
  (umask 077 && printf '%s' "$APPLE_DEVELOPER_ID_CERT_P12" | base64 --decode >"$tmp/cert.p12")
  # `security import` only takes the .p12 password as an argument, so openssl (which reads the
  # real one from the environment) re-wraps the certificate under a random one-time password,
  # with the SHA1/3DES algorithms macOS's importer accepts (OpenSSL 3 defaults to AES, which it
  # rejects; macOS's LibreSSL takes the same flags). The keychain is a throwaway with an empty password,
  # deleted when this step ends. Confirm on the first real macOS run (cli/release/README.md).
  local once
  once=$(openssl rand -hex 24)
  (umask 077 && PC_P12_PASSWORD=$APPLE_DEVELOPER_ID_CERT_PASSWORD PC_P12_ONCE=$once \
    openssl pkcs12 -in "$tmp/cert.p12" -passin env:PC_P12_PASSWORD -nodes -out "$tmp/cert.pem" &&
    PC_P12_ONCE=$once openssl pkcs12 -export -in "$tmp/cert.pem" -keypbe PBE-SHA1-3DES \
      -certpbe PBE-SHA1-3DES -macalg sha1 -passout env:PC_P12_ONCE -out "$tmp/cert-once.p12")
  rm -f "$tmp/cert.p12" "$tmp/cert.pem"
  security create-keychain -p "" "$keychain"
  security set-keychain-settings -lut 3600 "$keychain"
  security unlock-keychain -p "" "$keychain"
  security import "$tmp/cert-once.p12" -k "$keychain" -P "$once" -T /usr/bin/codesign >/dev/null
  rm -f "$tmp/cert-once.p12"
  security set-key-partition-list -S apple-tool:,apple: -s -k "" "$keychain" >/dev/null
  # shellcheck disable=SC2046
  security list-keychains -d user -s "$keychain" $(security list-keychains -d user | tr -d '"')
  identity=$(security find-identity -v -p codesigning "$keychain" |
    sed -n "s/.*\"\(Developer ID Application: .*($APPLE_TEAM_ID)\)\".*/\1/p" | head -n 1)
  [ -n "$identity" ] || die "no 'Developer ID Application' identity for team $APPLE_TEAM_ID in the certificate"

  mkdir -p "$tmp/notarize"
  for arch in amd64 arm64; do
    f="$stage/creator/creator_darwin_$arch"
    codesign --force --options runtime --timestamp --keychain "$keychain" --identifier "$BUNDLE_ID" --sign "$identity" "$f"
    codesign --verify --strict --verbose=2 "$f"
    cp "$f" "$tmp/notarize/creator_darwin_$arch"
  done
  # notarytool takes a zip, pkg or dmg, not a bare binary. A zip can't be stapled, so
  # Gatekeeper checks the ticket online the first time (docs/vendor/code-signing.md).
  ditto -c -k --keepParent "$tmp/notarize" "$tmp/creator-darwin.zip"
  # The App Store Connect API key is a file; its id and issuer are identifiers, not secrets.
  (umask 077 && printf '%s' "$APPLE_NOTARY_API_KEY_P8" | base64 --decode >"$tmp/notary.p8")
  local auth=(--key "$tmp/notary.p8" --key-id "$APPLE_NOTARY_API_KEY_ID" --issuer "$APPLE_NOTARY_API_ISSUER_ID")
  local result status id
  result=$(xcrun notarytool submit "$tmp/creator-darwin.zip" "${auth[@]}" --wait --timeout 45m --output-format json)
  status=$(printf '%s' "$result" | sed -n 's/.*"status" *: *"\([^"]*\)".*/\1/p')
  id=$(printf '%s' "$result" | sed -n 's/.*"id" *: *"\([^"]*\)".*/\1/p')
  if [ "$status" != Accepted ]; then
    [ -z "$id" ] || xcrun notarytool log "$id" "${auth[@]}" || true
    die "notarisation was not accepted (status: ${status:-unknown})"
  fi
  for arch in amd64 arm64; do repack "$stage" darwin "$arch"; done
  say "Signed with \"$identity\" and notarised (submission $id): creator_darwin_amd64, creator_darwin_arm64"
}

# Sets JSIGN_JAR: the pinned, checksum-verified jsign.
ensure_jsign() {
  local dir=${CREATOR_RELEASE_TOOLS_DIR:-$repo/.run/tools}/jsign jar got
  jar="$dir/jsign-$JSIGN_VERSION.jar"
  if [ ! -f "$jar" ]; then
    mkdir -p "$dir"
    curl -fsSL --proto '=https' --retry 3 -o "$jar.part" \
      "https://repo1.maven.org/maven2/net/jsign/jsign/$JSIGN_VERSION/jsign-$JSIGN_VERSION.jar"
    mv "$jar.part" "$jar"
  fi
  got=$(sha256 "$jar" | cut -d' ' -f1)
  [ "$got" = "$JSIGN_SHA256" ] || { rm -f "$jar"; die "jsign checksum mismatch: got $got"; }
  JSIGN_JAR=$jar
}

cmd_sign_windows() {
  local stage=$1 mode jar arch f tmp
  need_stage "$stage"
  detect_signing
  mode=$WINDOWS_MODE
  if [ "$mode" = none ]; then
    notice "Windows signing skipped" "No Artifact Signing or certificate secrets; creator.exe ships unsigned."
    return 0
  fi
  command -v java >/dev/null 2>&1 || die "Windows signing uses jsign, which needs Java"
  ensure_jsign
  jar=$JSIGN_JAR
  tmp=$(mktemp -d)
  chmod 700 "$tmp"
  local args=(--name "Creator (FaithTech PathCreators)" --alg SHA-256 --replace --quiet)
  case $mode in
    artifact-signing)
      # A short-lived token for the signing account (client credentials). The client secret
      # goes to curl in a 0600 file (--data @file), the token to jsign through the environment.
      local token
      (umask 077 && python3 -c 'import os, sys, urllib.parse
open(sys.argv[1], "w").write(urllib.parse.urlencode({
    "client_id": os.environ["AZURE_ARTIFACT_SIGNING_CLIENT_ID"],
    "client_secret": os.environ["AZURE_ARTIFACT_SIGNING_CLIENT_SECRET"],
    "grant_type": "client_credentials",
    "scope": "https://codesigning.azure.net/.default"}))' "$tmp/token-request")
      token=$(curl -fsS --proto '=https' -X POST --data @"$tmp/token-request" \
        "https://login.microsoftonline.com/$AZURE_ARTIFACT_SIGNING_TENANT_ID/oauth2/v2.0/token" |
        sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')
      rm -f "$tmp/token-request"
      [ -n "$token" ] || die "could not get an Artifact Signing token"
      [ -z "${GITHUB_ACTIONS:-}" ] || echo "::add-mask::$token"
      export PC_JSIGN_STOREPASS=$token
      args+=(--storetype TRUSTEDSIGNING --keystore "${AZURE_ARTIFACT_SIGNING_ENDPOINT#https://}"
        --storepass env:PC_JSIGN_STOREPASS
        --alias "$AZURE_ARTIFACT_SIGNING_ACCOUNT/$AZURE_ARTIFACT_SIGNING_PROFILE"
        --tsaurl http://timestamp.acs.microsoft.com --tsmode RFC3161)
      ;;
    pkcs12)
      PC_JSIGN_STOREPASS=$(cat "$CREATOR_WINDOWS_SIGNING_PFX_PASSWORD_FILE")
      export PC_JSIGN_STOREPASS
      args+=(--storetype PKCS12 --keystore "$CREATOR_WINDOWS_SIGNING_PFX" --storepass env:PC_JSIGN_STOREPASS)
      [ -z "${CREATOR_WINDOWS_SIGNING_TSA_URL:-}" ] || args+=(--tsaurl "$CREATOR_WINDOWS_SIGNING_TSA_URL")
      ;;
  esac
  for arch in amd64 arm64; do
    f="$stage/creator/creator_windows_$arch.exe"
    java -jar "$jar" "${args[@]}" "$f"
    # The signature must now be there: extract it and show who signed.
    cp "$f" "$tmp/check.exe"
    java -jar "$jar" extract --format PEM "$tmp/check.exe" >/dev/null
    [ -s "$tmp/check.exe.sig.pem" ] || die "creator_windows_$arch.exe has no signature after signing"
    openssl pkcs7 -in "$tmp/check.exe.sig.pem" -print_certs -noout | sed -n '1s/^subject=/  signed by: /p'
    rm -f "$tmp"/check.*
    repack "$stage" windows "$arch"
  done
  rm -rf "$tmp"
  unset PC_JSIGN_STOREPASS
  say "Signed creator_windows_amd64.exe and creator_windows_arm64.exe ($mode)"
}

# file:///dir or s3://bucket/prefix
storage_target() {
  local target=${1:-${CREATOR_RELEASE_STORAGE:-}}
  printf '%s' "$target"
}
s3() {
  command -v aws >/dev/null 2>&1 || die "the aws CLI is needed for s3:// release storage"
  local endpoint=()
  [ -z "${CREATOR_RELEASE_S3_ENDPOINT:-}" ] || endpoint=(--endpoint-url "$CREATOR_RELEASE_S3_ENDPOINT")
  aws "${endpoint[@]+"${endpoint[@]}"}" s3 "$@"
}

# Check a channel or release folder: SHA256SUMS signed by the key, files match their sums.
# Prints the names of the files that match.
verified_files() {
  local dir=$1 pem=$2 sum name
  [ -f "$dir/SHA256SUMS" ] && [ -f "$dir/SHA256SUMS.sig" ] || return 0
  openssl dgst -sha256 -verify "$pem" -signature "$dir/SHA256SUMS.sig" "$dir/SHA256SUMS" >/dev/null 2>&1 || return 0
  sed 1d "$dir/SHA256SUMS" | while read -r sum name; do
    name=${name#\*}
    [ -f "$dir/$name" ] && [ "$(sha256 "$dir/$name" | cut -d' ' -f1)" = "$sum" ] && printf '%s\n' "$name"
  done
}

# The version a channel.json file names (empty if it names none).
read_channel() { # file
  sed -n 's/.*"version" *: *"\([0-9A-Za-z][0-9A-Za-z.+_-]*\)".*/\1/p' "$1" | head -n 1
}

# Sets REMOTE_CHANNEL: the version the storage's channel.json points at, or empty when there is
# no channel.json yet (not found: a missing file, S3 404 / NoSuchKey). Any other failure (no
# access, network, an unreadable or invalid pointer) stops the pipeline, so fetch-channel and
# upload's overwrite guard never act on a false "no channel". Called directly, never in $( ).
load_remote_channel() { # target
  local target=$1 file tmp err
  REMOTE_CHANNEL=""
  tmp=$(mktemp -d)
  case $target in
    file://*)
      file="${target#file://}/channel.json"
      if [ ! -e "$file" ]; then rm -rf "$tmp"; return 0; fi
      [ -r "$file" ] && [ -f "$file" ] || { rm -rf "$tmp"; die "can't read $file"; }
      ;;
    s3://*)
      file="$tmp/channel.json"
      if ! s3 cp --only-show-errors "${target%/}/channel.json" "$file" >/dev/null 2>"$tmp/err"; then
        err=$(cat "$tmp/err")
        rm -rf "$tmp"
        case $err in
          *"(404)"* | *NoSuchKey* | *"does not exist"* | *"Not Found"*) return 0 ;;
        esac
        die "can't read ${target%/}/channel.json (not a missing file, so nothing is assumed): $err"
      fi
      ;;
    *) rm -rf "$tmp"; die "unknown release storage: $target (file:///dir or s3://bucket/prefix)" ;;
  esac
  REMOTE_CHANNEL=$(read_channel "$file")
  rm -rf "$tmp"
  [ -n "$REMOTE_CHANNEL" ] || die "${target%/}/channel.json names no valid version; fix it before releasing"
}

cmd_fetch_channel() {
  local stage=$1 target current
  need_stage "$stage"
  target=$(storage_target "${2:-}")
  rm -rf "$stage/plugin-current"
  if [ -z "$target" ]; then
    notice "No live plugin channel" "CREATOR_RELEASE_STORAGE is not set: the channel holds only this plugin version."
    return 0
  fi
  load_remote_channel "$target"
  current=$REMOTE_CHANNEL
  mkdir -p "$stage/plugin-current"
  if [ -n "$current" ]; then
    case $target in
      file://*) [ ! -d "${target#file://}/$current/plugin" ] || cp -R "${target#file://}/$current/plugin/." "$stage/plugin-current/" ;;
      s3://*) s3 sync --only-show-errors "${target%/}/$current/plugin/" "$stage/plugin-current/" ;;
    esac
  fi
  say "Fetched the live plugin channel of ${current:-no version yet} ($(find "$stage/plugin-current" -name 'faithtech-plugin_*.tar.gz' | wc -l | tr -d ' ') bundles)"
}

cmd_plugin() {
  local stage=$1 name kept=0
  need_stage "$stage"
  [ -n "${CREATOR_SIGNING_KEY:-}" ] || die "CREATOR_SIGNING_KEY is not set (the plugin channel is signed with the release key)"
  [ -f "$stage/public-key.pem" ] || die "run build first"
  rm -rf "$stage/plugin"
  mkdir -p "$stage/plugin"
  # Older bundles stay so a running event can stay pinned, but only ones the live channel's
  # signature vouches for: a bundle slipped into the storage is never re-signed.
  if [ -d "$stage/plugin-current" ]; then
    for name in $(verified_files "$stage/plugin-current" "$stage/public-key.pem"); do
      case $name in faithtech-plugin_*.tar.gz) cp "$stage/plugin-current/$name" "$stage/plugin/" && kept=$((kept + 1)) ;; esac
    done
  fi
  [ "$kept" -eq 0 ] || say "Kept $kept bundle(s) from the live channel"
  "$repo/creator-plugin/package.sh" "$stage/plugin" | sed -n '1p'
  openssl dgst -sha256 -verify "$stage/public-key.pem" -signature "$stage/plugin/SHA256SUMS.sig" "$stage/plugin/SHA256SUMS" >/dev/null ||
    die "the plugin channel's signature doesn't match the key built into creator"
}

cmd_seal() {
  local stage=$1 version dir passin=()
  need_stage "$stage"
  [ -n "${CREATOR_SIGNING_KEY:-}" ] || die "CREATOR_SIGNING_KEY is not set"
  [ -f "$stage/version" ] || die "run build first"
  version=$(cat "$stage/version")
  dir="$stage/creator"
  while IFS= read -r line; do passin+=("$line"); done < <(passin_args)
  # The private key must be the half of the key built into creator, or every update would fail.
  if [ "$(openssl pkey -in "$CREATOR_SIGNING_KEY" "${passin[@]+"${passin[@]}"}" -pubout -outform DER | openssl base64 -A)" != \
    "$(openssl pkey -pubin -in "$stage/public-key.pem" -outform DER | openssl base64 -A)" ]; then
    die "CREATOR_SIGNING_KEY is not the key whose public half was built into creator"
  fi
  # The version line is signed with the sums, so an old release can't pass as this one.
  (cd "$dir" && { printf 'version %s\n' "$version"; sha256 creator_*; } >SHA256SUMS)
  openssl dgst -sha256 -sign "$CREATOR_SIGNING_KEY" "${passin[@]+"${passin[@]}"}" -out "$dir/SHA256SUMS.sig" "$dir/SHA256SUMS"
  openssl dgst -sha256 -verify "$stage/public-key.pem" -signature "$dir/SHA256SUMS.sig" "$dir/SHA256SUMS" >/dev/null
  cp "$here/install.sh" "$here/install.ps1" "$dir/"
  say "Sealed Creator $version: SHA256SUMS ($(($(wc -l <"$dir/SHA256SUMS") - 1)) files) signed (RSA, SHA-256, PKCS#1 v1.5)"
}

cmd_verify() {
  local stage=$1 root=${2:-} creator_dir plugin_dir api_creator api_plugin version dir
  need_stage "$stage"
  version=$(cat "$stage/version")
  creator_dir="$stage/creator" plugin_dir="$stage/plugin"
  api_creator=$creator_dir api_plugin=$plugin_dir
  if [ -n "$root" ]; then
    # An uploaded storage root: check what channel.json points at, through the API's own lookup.
    [ -f "$root/channel.json" ] && [ "$(read_channel "$root/channel.json")" = "$version" ] || die "$root/channel.json does not point at $version"
    creator_dir="$root/$version/creator" plugin_dir="$root/$version/plugin"
    api_creator=$root api_plugin=$root
  fi
  for dir in "$creator_dir" "$plugin_dir"; do
    openssl dgst -sha256 -verify "$stage/public-key.pem" -signature "$dir/SHA256SUMS.sig" "$dir/SHA256SUMS" >/dev/null ||
      die "$dir/SHA256SUMS is not signed by the key built into creator"
  done
  [ "$(sed -n '1s/^version //p' "$creator_dir/SHA256SUMS")" = "$version" ] || die "the signed version line is not $version"
  say "Checked: both checksum lists are signed by the release key; Creator $version"

  # The API's own code must accept the folder and render both installers from it.
  if command -v uv >/dev/null 2>&1; then
    (cd "$repo/backend" && PC_RELEASE_DIR="$api_creator" PC_PLUGIN_DIR="$api_plugin" PC_PUBLIC_KEY_FILE="$stage/public-key.pem" \
      PC_VERSION="$version" uv run --frozen --quiet python - <<'PY'
import os
from pathlib import Path

from pathcreators.creator_session.plugins import load_channel, pinned_bundle
from pathcreators.security.device.downloads import load_release, render_script, resolve_folder

release = load_release(resolve_folder(Path(os.environ["PC_RELEASE_DIR"]), "creator"))
assert release is not None, "the API can't load the release folder"
assert release.version == os.environ["PC_VERSION"], release.version
assert len(release.binaries) == 6, [b.name for b in release.binaries]
key = Path(os.environ["PC_PUBLIC_KEY_FILE"]).read_text()
for name in ("install.sh", "install.ps1"):
    script = render_script(release, name, base_url="https://pathcreators.example.org", signing_key=key,
                           pinned_version=release.version)
    left = [p for p in ("@@PATHCREATORS_URL@@", "@@CREATOR_VERSION@@", "@@SIGNING_KEY_") if p in script]
    assert not left, f"{name} still has placeholders {left}"
channel = load_channel(Path(os.environ["PC_PLUGIN_DIR"]))
assert channel is not None and pinned_bundle(channel, None) is not None, "the API can't load the plugin channel"
assert channel.version and release.version == os.environ["PC_VERSION"]
print(f"Checked: the API loads the release ({len(release.files)} files) and the plugin channel "
      f"({channel.version}), and renders install.sh and install.ps1")
PY
    )
  elif [ -n "${CI:-}" ]; then
    die "uv is needed to check the folder with the API's code"
  else
    notice "API check skipped" "uv is not installed"
  fi

  # The installers, for real, against this folder (cli/release/output_test.go).
  local log
  log=$(mktemp)
  if ! (cd "$cli" && CREATOR_RELEASE_UNDER_TEST="$creator_dir" CREATOR_PLUGIN_UNDER_TEST="$plugin_dir" \
    CREATOR_RELEASE_PUBLIC_KEY_FILE="$stage/public-key.pem" CREATOR_RELEASE_EXPECT_VERSION="$version" \
    go test ./release -run 'TestReleaseOutput' -count=1 -v) >"$log" 2>&1; then
    cat "$log"
    rm -f "$log"
    die "the release folder failed its checks (go test ./release -run TestReleaseOutput)"
  fi
  grep -E '^ *--- (PASS|SKIP)|^ok|output_test.go' "$log" || true
  rm -f "$log"
}

# Upload to <storage>/<version>/{creator,plugin}/, then write channel.json last: a failed upload
# leaves the pointer, and so the API, on the previous version. The live version is never
# overwritten; re-running a release whose upload failed replaces its incomplete folder.
cmd_upload() {
  local stage=$1 target version current root
  need_stage "$stage"
  target=$(storage_target "${2:-}")
  version=$(cat "$stage/version")
  if [ -z "$target" ]; then
    notice "Upload skipped" "CREATOR_RELEASE_STORAGE is not set. The signed release is in the workflow artifact; go-live: upload it to the API's release folder."
    return 0
  fi
  [ -f "$stage/creator/SHA256SUMS.sig" ] && [ -f "$stage/plugin/SHA256SUMS.sig" ] || die "seal the release first"
  load_remote_channel "$target"
  current=$REMOTE_CHANNEL
  [ "$current" != "$version" ] || die "$version is the version being served; release a new version instead of overwriting it"
  case $target in
    file://*)
      root=${target#file://}
      mkdir -p "$root"
      local incoming="$root/.incoming-$version-$$"
      rm -rf "$incoming"
      mkdir -p "$incoming"
      cp -R "$stage/creator" "$incoming/creator"
      cp -R "$stage/plugin" "$incoming/plugin"
      rm -rf "${root:?}/${version:?}"
      mv "$incoming" "$root/$version"
      printf '{"version": "%s"}\n' "$version" >"$root/.channel.json.$$"
      # rename(2): the API sees the old pointer or the new one, never a half-written file.
      python3 -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "$root/.channel.json.$$" "$root/channel.json"
      ;;
    s3://*)
      local sub want got pointer
      for sub in creator plugin; do
        s3 sync --only-show-errors --delete "$stage/$sub/" "${target%/}/$version/$sub/"
      done
      # Every file must be there before the pointer moves.
      want=$( (cd "$stage" && find creator plugin -type f) | wc -l | tr -d ' ')
      got=$(s3 ls --recursive "${target%/}/$version/" | wc -l | tr -d ' ')
      [ "$got" = "$want" ] || die "the storage holds $got of the $want files for $version; channel.json still points at ${current:-nothing}"
      pointer=$(mktemp)
      printf '{"version": "%s"}\n' "$version" >"$pointer"
      s3 cp --only-show-errors --content-type application/json --cache-control no-cache "$pointer" "${target%/}/channel.json"
      rm -f "$pointer"
      ;;
    *) die "unknown release storage: $target (file:///dir or s3://bucket/prefix)" ;;
  esac
  say "Uploaded Creator $version to $target; channel.json now points at it (was ${current:-nothing})"
  notice "Release uploaded" "The API now serves $version (unless PATHCREATORS_CREATOR_RELEASE_VERSION pins another version)."
}

# Paths are made absolute: steps change directory.
abs() { case ${1:-} in /* | "") printf '%s' "${1:-}" ;; *) printf '%s/%s' "$PWD" "$1" ;; esac; }
sub=${1:-}
[ $# -gt 0 ] && shift
case $sub in
  plan) cmd_plan ;;
  build) cmd_build "$(abs "${1:-}")" ;;
  sign-macos) cmd_sign_macos "$(abs "${1:-}")" ;;
  sign-windows) cmd_sign_windows "$(abs "${1:-}")" ;;
  fetch-channel) cmd_fetch_channel "$(abs "${1:-}")" "${2:-}" ;;
  plugin) cmd_plugin "$(abs "${1:-}")" ;;
  seal) cmd_seal "$(abs "${1:-}")" ;;
  verify) cmd_verify "$(abs "${1:-}")" "$(abs "${2:-}")" ;;
  upload) cmd_upload "$(abs "${1:-}")" "${2:-}" ;;
  *) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
