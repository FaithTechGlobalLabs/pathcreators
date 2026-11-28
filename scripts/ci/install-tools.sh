#!/usr/bin/env bash
# Install pinned, checksum-verified CI tools into a bin folder (default ~/.local/bin).
#
#   scripts/ci/install-tools.sh [--bin <dir>] gitleaks actionlint tflint
#
# Used by .github/workflows/ci.yml and by developers who lack a tool `just ci` needs.
# Each archive is checked against the SHA-256 pinned below (copied from the release's
# checksums file); a mismatch aborts before anything is installed. Bump a version by
# updating its version and all four hashes together.
set -euo pipefail

bin="$HOME/.local/bin"
if [ "${1:-}" = --bin ]; then bin=$2; shift 2; fi
[ $# -gt 0 ] || { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

os=$(uname -s | tr '[:upper:]' '[:lower:]')
case "$(uname -m)" in
  x86_64|amd64) arch=amd64 ;;
  arm64|aarch64) arch=arm64 ;;
  *) echo "unsupported CPU: $(uname -m)" >&2; exit 1 ;;
esac
platform="${os}_${arch}"

GITLEAKS_VERSION=8.30.1
ACTIONLINT_VERSION=1.7.12
TFLINT_VERSION=0.66.0

# <tool>:<platform> <sha256>
sums() {
  cat <<'SUMS'
gitleaks:linux_amd64 551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
gitleaks:linux_arm64 e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080
gitleaks:darwin_arm64 b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5
actionlint:linux_amd64 8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
actionlint:linux_arm64 325e971b6ba9bfa504672e29be93c24981eeb1c07576d730e9f7c8805afff0c6
actionlint:darwin_amd64 5b44c3bc2255115c9b69e30efc0fecdf498fdb63c5d58e17084fd5f16324c644
actionlint:darwin_arm64 aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f
tflint:linux_amd64 22be11cadc25cd02401e94c0ccc91aa63467debb8485c2a755d98f4c0a9d1e2e
tflint:linux_arm64 1105a0a5ddee7cdac7957a3475571a946b839192ea1bc0c722c6c4686001067e
tflint:darwin_amd64 e2d98b60adb2602a252ee9efb036e237edf13c8fda91f4d513d3357e1a01a889
tflint:darwin_arm64 859b26af07ead7e65cee7eec9d050b2e2571dc28395b7a39191cae088cd67803
SUMS
}

sha256() { (sha256sum "$1" 2>/dev/null || shasum -a 256 "$1") | cut -d' ' -f1; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$bin"

for tool in "$@"; do
  case "$tool" in
    gitleaks)
      gl_platform=${platform/amd64/x64}
      url="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_${gl_platform}.tar.gz" ;;
    actionlint)
      url="https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/actionlint_${ACTIONLINT_VERSION}_${platform}.tar.gz" ;;
    tflint)
      url="https://github.com/terraform-linters/tflint/releases/download/v${TFLINT_VERSION}/tflint_${platform}.zip" ;;
    *) echo "unknown tool: $tool" >&2; exit 2 ;;
  esac
  want=$(sums | awk -v k="$tool:$platform" '$1 == k { print $2 }')
  [ -n "$want" ] || { echo "no pinned checksum for $tool on $platform" >&2; exit 1; }
  archive="$work/$(basename "$url")"
  curl -fsSL --retry 3 -o "$archive" "$url"
  got=$(sha256 "$archive")
  if [ "$got" != "$want" ]; then
    echo "checksum mismatch for $tool: got $got, want $want" >&2
    exit 1
  fi
  mkdir -p "$work/$tool"
  case "$archive" in
    *.zip) unzip -q -o "$archive" -d "$work/$tool" ;;
    *) tar -xzf "$archive" -C "$work/$tool" ;;
  esac
  install -m 0755 "$work/$tool/$tool" "$bin/$tool"
  echo "installed $tool ($(basename "$url"), sha256 verified) to $bin"
done
