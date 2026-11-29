#!/usr/bin/env bash
# Install the pinned, checksum-verified GoReleaser that releases Creator (E14.S4).
#
#   cli/release/install-goreleaser.sh [bin-dir]      # default: ~/.local/bin
#
# Used by .github/workflows/release.yml and by `just release-dry-run` (into .run/tools/bin).
# The archive is checked against the SHA-256 pinned below (copied from the release's
# checksums.txt); a mismatch aborts before anything is installed. Bump the version and all four
# hashes together.
set -euo pipefail

bin=${1:-$HOME/.local/bin}
GORELEASER_VERSION=2.20.2

case "$(uname -s)" in
  Linux) os=Linux ;;
  Darwin) os=Darwin ;;
  *) echo "unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac
case "$(uname -m)" in
  x86_64 | amd64) arch=x86_64 ;;
  arm64 | aarch64) arch=arm64 ;;
  *) echo "unsupported CPU: $(uname -m)" >&2; exit 1 ;;
esac

case "$os/$arch" in
  Linux/x86_64) want=f3d24969a7389a46613875711d15a96d8f6ef1553d84c6ace09d69ac1e7d44c0 ;;
  Linux/arm64) want=f0fa989c3531348e8f975aac647eb187a09046f8a34c54e0b79bed66c84b7f96 ;;
  Darwin/x86_64) want=58814536817f6ad787607ed7dfc9e774b3f1334dcffc87002ae2a54fd7b5c5c1 ;;
  Darwin/arm64) want=4e68482f6bbdb2d3ce7f835be50a4eb7287ee999cefc563c49c5f42ad3778c78 ;;
esac

if command -v "$bin/goreleaser" >/dev/null 2>&1 &&
  "$bin/goreleaser" --version 2>/dev/null | grep -q "GitVersion: *$GORELEASER_VERSION\$"; then
  echo "goreleaser $GORELEASER_VERSION is already in $bin"
  exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
archive="$work/goreleaser_${os}_${arch}.tar.gz"
curl -fsSL --proto '=https' --retry 3 -o "$archive" \
  "https://github.com/goreleaser/goreleaser/releases/download/v${GORELEASER_VERSION}/goreleaser_${os}_${arch}.tar.gz"
got=$( (sha256sum "$archive" 2>/dev/null || shasum -a 256 "$archive") | cut -d' ' -f1)
if [ "$got" != "$want" ]; then
  echo "checksum mismatch for goreleaser: got $got, want $want" >&2
  exit 1
fi
tar -xzf "$archive" -C "$work" goreleaser
mkdir -p "$bin"
install -m 0755 "$work/goreleaser" "$bin/goreleaser"
echo "installed goreleaser $GORELEASER_VERSION (sha256 verified) to $bin"
