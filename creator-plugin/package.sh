#!/usr/bin/env bash
# Package the FaithTech plugin into the signed plugin channel (E06.S6, CRT-06, INS-09).
#
#   creator-plugin/package.sh [out-dir]        # default: .run/creator-plugin
#
# 1. Checks the manifest, and runs `claude plugin validate` on the staged plugin (with its
#    skill) when Claude Code is installed.
# 2. Writes faithtech-plugin_<version>.tar.gz, reproducibly (sorted, fixed owner and time). If
#    skill/faithtech/ holds a SKILL.md (the FaithTech skill, E09), it is bundled as
#    skills/faithtech/, with the plugin's version written into its frontmatter
#    (metadata.version) and without the files written for people, which
#    skill/faithtech/.not-for-claude lists (the outline, the review pack, the dry runs).
#    Bundles of other versions already in out-dir stay, so an event can stay pinned to one.
# 3. Rewrites SHA256SUMS ("version <this version>", then a line per bundle) and signs it with
#    the Creator release key (RSA, SHA-256, PKCS#1 v1.5), exactly like cli/release/build-local.sh,
#    then checks the signature.
#
# Environment: CREATOR_SIGNING_KEY (PEM private key; CREATOR_SIGNING_KEY_PASSWORD_FILE if it is
# encrypted). Without it, the development key in .run/creator-release-key/ is used (made on the
# first run, git-ignored; never commit or ship it). Serve the folder with
# PATHCREATORS_CREATOR_PLUGIN_DIR=<out-dir>.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
out=${1:-$repo/.run/creator-plugin}
key_dir=${CREATOR_RELEASE_KEY_DIR:-$repo/.run/creator-release-key}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi
}

command -v openssl >/dev/null 2>&1 || { echo "openssl is needed to sign the plugin channel." >&2; exit 1; }
version=$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' "$here/.claude-plugin/plugin.json" | head -n 1)
name=$(sed -n 's/^ *"name": *"\([^"]*\)".*/\1/p' "$here/.claude-plugin/plugin.json" | head -n 1)
[ "$name" = faithtech ] || { echo "plugin.json must name the plugin \"faithtech\" (found \"$name\")." >&2; exit 1; }
printf '%s' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.]+)?$' ||
  { echo "plugin.json needs a version like 1.2.0 (found \"$version\")." >&2; exit 1; }
stage=$(mktemp -d)
public_pem=$(mktemp)
trap 'rm -rf "$stage" "$public_pem"' EXIT
mkdir -p "$stage/faithtech"
(cd "$here" && tar -cf - --exclude=package.sh --exclude='*_test*' --exclude=tests .) | tar -xf - -C "$stage/faithtech"
if [ -f "$repo/skill/faithtech/SKILL.md" ]; then
  # The FaithTech skill (E09.S1) ships at the plugin's version: its frontmatter's
  # metadata.version ("source" in the repository) becomes $version, which "creator doctor"
  # checks. The files in .not-for-claude are for the people who review the skill, not for
  # Claude; the skill-facts and demo tests read the same list.
  skill="$stage/faithtech/skills/faithtech"
  mkdir -p "$skill"
  (cd "$repo/skill/faithtech" && tar -cf - -X .not-for-claude .) | tar -xf - -C "$skill"
  awk -v v="$version" '
    NR == 1 { fm = ($0 == "---") }
    fm && NR > 1 && $0 == "---" { fm = 0 }
    fm && /^metadata:/ { meta = 1; print; next }
    fm && /^[^ \t]/ { meta = 0 }
    fm && meta && /^[ \t]+version:/ && !done { sub(/version:.*/, "version: \"" v "\""); done = 1 }
    { print }
    END { exit done ? 0 : 1 }
  ' "$repo/skill/faithtech/SKILL.md" >"$skill/SKILL.md" ||
    { echo "skill/faithtech/SKILL.md needs \"metadata:\" with \"  version: source\" in its frontmatter." >&2; exit 1; }
fi

# Validate what ships (the plugin with its skill), not just the source folder.
if command -v claude >/dev/null 2>&1; then
  claude plugin validate "$stage/faithtech" </dev/null >/dev/null ||
    { claude plugin validate "$stage/faithtech" </dev/null; exit 1; }
fi

mkdir -p "$out"
bundle="faithtech-plugin_${version}.tar.gz"
# Reproducible: same sources, same bytes on every machine, which needs GNU tar (--sort,
# --mtime, --owner). macOS ships bsdtar as tar; Homebrew's gnu-tar installs GNU tar as gtar.
tar_bin=
for candidate in gtar tar; do
  if "$candidate" --version 2>/dev/null | grep 'GNU tar' >/dev/null; then tar_bin=$candidate && break; fi
done
[ -n "$tar_bin" ] || { echo "GNU tar is needed to package the plugin reproducibly (macOS: brew install gnu-tar)." >&2; exit 1; }
(cd "$stage/faithtech" && "$tar_bin" --sort=name --mtime='2026-01-01 00:00:00Z' --owner=0 --group=0 \
  --numeric-owner --mode='u+rwX,go+rX,go-w' -cf - .) | gzip -n -9 >"$out/$bundle"

(cd "$out" && { printf 'version %s\n' "$version"; sha256 faithtech-plugin_*.tar.gz; } >SHA256SUMS)

signing_key=${CREATOR_SIGNING_KEY:-$key_dir/signing-key.pem}
passin=()
if [ -n "${CREATOR_SIGNING_KEY_PASSWORD_FILE:-}" ]; then passin=(-passin "file:$CREATOR_SIGNING_KEY_PASSWORD_FILE"); fi
if [ -z "${CREATOR_SIGNING_KEY:-}" ] && [ ! -f "$signing_key" ]; then
  mkdir -p "$key_dir" && chmod 700 "$key_dir"
  (umask 077 && openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$signing_key" 2>/dev/null)
  echo "Made a development signing key in $key_dir (git-ignored; never commit it)."
fi
openssl pkey -in "$signing_key" "${passin[@]+"${passin[@]}"}" -pubout -out "$public_pem"
openssl dgst -sha256 -sign "$signing_key" "${passin[@]+"${passin[@]}"}" -out "$out/SHA256SUMS.sig" "$out/SHA256SUMS"
openssl dgst -sha256 -verify "$public_pem" -signature "$out/SHA256SUMS.sig" "$out/SHA256SUMS" >/dev/null

echo "FaithTech plugin $version: $out/$bundle (signed channel in $out)"
echo "Serve it with: export PATHCREATORS_CREATOR_PLUGIN_DIR=$out"
