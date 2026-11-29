#!/usr/bin/env bash
# Device matrix for the Creator installers (E14.S4.T2), against a release the pipeline built.
#
#   cli/release/device-matrix.sh [storage-dir]    # default: .run/release-dry-run/storage
#                                                 # (run `just release-dry-run` first)
#   PC_MATRIX_KEEP_IMAGES=1 ...                   # keep the pc-e14s4-* images for the next run
#
# Linux: the real one-liner, as an ordinary user (no sudo in the image), in throwaway
#   containers for Ubuntu 22.04, Ubuntu 24.04 and Debian 12 (curl), Ubuntu 22.04 with only wget
#   (its desktop has no curl), and Alpine with LibreSSL (the openssl macOS ships). Each container's
#   only network is a busybox file server on its own loopback (--network none, shared
#   namespace), serving the release folder at /api/creator/download/ and install.sh as the API
#   renders it. Then `creator --version` and `creator doctor`.
# Windows: install.ps1 checked with PSScriptAnalyzer against the Windows PowerShell 5.1 profile
#   of Windows 10 (syntax, commands, .NET types), with a known-bad control script. PowerShell 7
#   runs the installer for real in `pipeline.sh verify`. No Linux image provides Windows
#   PowerShell 5.1: that needs a Windows machine (docs/engineering/device-matrix.md).
#
# Images are built once with the network (apt/apk, PowerShell Gallery); the test containers have
# none. Everything is named pc-e14s4-* and removed at the end. Results: .run/device-matrix/.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
storage=${1:-$repo/.run/release-dry-run/storage}
# The version the storage's channel.json points at, as the API resolves it.
current=$(sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p' "$storage/channel.json" 2>/dev/null || true)
release="$storage/$current/creator"
out="$repo/.run/device-matrix"
PSSA_VERSION=1.25.0
PS51_PROFILE=win-48_x64_10.0.17763.0_5.1.17763.316_x64_4.0.30319.42000_framework
# Base images are pinned by digest (the tags are for readers).
BUSYBOX_IMAGE=busybox:1.37@sha256:1487d0af5f52b4ba31c7e465126ee2123fe3f2305d638e7827681e7cf6c83d5e
PWSH_IMAGE=$(sed -n 's/^const PwshImage = "\(.*\)"$/\1/p' "$here/ps1_test.go")

[ -n "$current" ] && [ -f "$release/SHA256SUMS" ] || { echo "No release in $storage: run just release-dry-run first." >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker is needed." >&2; exit 1; }
rm -rf "$out"
mkdir -p "$out/www/api/creator/download" "$out/logs"
run_id=$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')
containers=()
images=()
cleanup() {
  local c
  for c in "${containers[@]+"${containers[@]}"}"; do docker rm -f "$c" >/dev/null 2>&1 || true; done
  if [ -z "${PC_MATRIX_KEEP_IMAGES:-}" ]; then
    for c in "${images[@]+"${images[@]}"}"; do docker rmi "$c" >/dev/null 2>&1 || true; done
  fi
}
trap cleanup EXIT

version=$(sed -n '1s/^version //p' "$release/SHA256SUMS")
key_b64=$(openssl pkey -pubin -in "$storage/../stage/public-key.pem" -outform DER 2>/dev/null | openssl base64 -A) ||
  { echo "No public key next to the release (stage/public-key.pem)." >&2; exit 1; }
# Any port works: it is on the containers' own loopback, which nothing else on this machine shares.
port=$((20000 + $(od -An -N2 -tu2 /dev/urandom | tr -d ' ') % 20000))
url="http://127.0.0.1:$port"

# The served tree: the release files, and install.sh rendered by the API's own code.
cp -L "$release"/creator_* "$release"/SHA256SUMS "$release"/SHA256SUMS.sig "$out/www/api/creator/download/"
(cd "$repo/backend" && PC_RELEASE_DIR="$storage" PC_KEY="$key_b64" PC_URL="$url" PC_OUT="$out/www/api/creator/install.sh" \
  uv run --frozen --quiet python - <<'PY'
import os
from pathlib import Path

from pathcreators.security.device.downloads import load_release, render_script, resolve_folder

release = load_release(resolve_folder(Path(os.environ["PC_RELEASE_DIR"]), "creator"))
assert release is not None
script = render_script(release, "install.sh", base_url=os.environ["PC_URL"], signing_key=os.environ["PC_KEY"],
                       pinned_version=release.version)
Path(os.environ["PC_OUT"]).write_text(script)
PY
)
chmod -R a+rX "$out/www"

build_image() { # name, Dockerfile on stdin
  local name=$1
  images+=("$name")
  docker build -q -t "$name" - >/dev/null
}

say() { printf '%s\n' "$*"; }
say "Building device images (network only here)..."
build_image pc-e14s4-ubuntu-22.04 <<'EOF'
FROM ubuntu:22.04@sha256:b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates curl openssl >/dev/null && rm -rf /var/lib/apt/lists/* && useradd -m builder
USER builder
EOF
build_image pc-e14s4-ubuntu-22.04-wget <<'EOF'
FROM ubuntu:22.04@sha256:b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates wget openssl >/dev/null && rm -rf /var/lib/apt/lists/* && useradd -m builder
USER builder
EOF
build_image pc-e14s4-ubuntu-24.04 <<'EOF'
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates curl openssl >/dev/null && rm -rf /var/lib/apt/lists/* && useradd -m builder
USER builder
EOF
build_image pc-e14s4-debian-12 <<'EOF'
FROM debian:12@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates curl openssl >/dev/null && rm -rf /var/lib/apt/lists/* && useradd -m builder
USER builder
EOF
build_image pc-e14s4-alpine-libressl <<'EOF'
FROM alpine:3.22@sha256:2e0b81d60597f449baa56dc25d355367869d2dca4cd57e866f1e2b52af3eb55f
# macOS ships LibreSSL as /usr/bin/openssl; Alpine names it libressl.
RUN apk add --no-cache curl libressl && ln -s /usr/bin/libressl /usr/local/bin/openssl && adduser -D builder
USER builder
EOF
build_image pc-e14s4-pwsh-pssa <<EOF
FROM $PWSH_IMAGE
RUN pwsh -NoProfile -Command "Set-PSRepository PSGallery -InstallationPolicy Trusted; Install-Module PSScriptAnalyzer -RequiredVersion $PSSA_VERSION -Scope AllUsers -Force"
EOF

fs="pc-e14s4-fs-$run_id"
containers+=("$fs")
docker run -d --rm --name "$fs" --network none -v "$out/www:/www:ro" "$BUSYBOX_IMAGE" \
  httpd -f -p "127.0.0.1:$port" -h /www >/dev/null

# What runs inside each device, as the user "builder".
cat >"$out/device.sh" <<'EOF'
set -u
echo "## os: $(. /etc/os-release && echo "$PRETTY_NAME")"
echo "## user: $(id -un) (uid $(id -u))"
echo "## openssl: $(openssl version)"
case $FETCH in
  curl) echo "## one-liner: curl -fsSL $URL/api/creator/install.sh | sh"; curl -fsSL "$URL/api/creator/install.sh" | sh ;;
  wget) echo "## one-liner: wget -qO- $URL/api/creator/install.sh | sh"; wget -qO- "$URL/api/creator/install.sh" | sh ;;
esac
echo "## install exit: $?"
ls -l "$HOME/.local/bin/creator" 2>&1
echo "## version: $("$HOME/.local/bin/creator" --version 2>&1)"
"$HOME/.local/bin/creator" doctor 2>&1
echo "## doctor exit: $?"
EOF

devices="ubuntu-22.04:curl ubuntu-22.04-wget:wget ubuntu-24.04:curl debian-12:curl alpine-libressl:curl"
failed=0
{
  echo "| Device | OS | openssl | One-liner | Installed (no admin) | creator --version | creator doctor |"
  echo "| --- | --- | --- | --- | --- | --- | --- |"
} >"$out/results.md"
for entry in $devices; do
  dev=${entry%%:*} fetch=${entry#*:}
  name="pc-e14s4-$dev-$run_id"
  containers+=("$name")
  log="$out/logs/$dev.log"
  docker run --rm --name "$name" --network "container:$fs" -e URL="$url" -e FETCH="$fetch" \
    -v "$out/device.sh:/device.sh:ro" "pc-e14s4-$dev" sh /device.sh >"$log" 2>&1 || true
  os=$(sed -n 's/^## os: //p' "$log")
  ssl=$(sed -n 's/^## openssl: //p' "$log")
  user=$(sed -n 's/^## user: //p' "$log")
  install_ok=no
  if grep -q '^## install exit: 0$' "$log" && grep -q 'matches its SHA-256 checksum' "$log" &&
    grep -q 'signed by PathCreators' "$log" && grep -q "Installed: /home/builder/.local/bin/creator" "$log"; then
    install_ok=yes
  fi
  got_version=$(sed -n 's/^## version: creator \([^ ]*\).*/\1/p' "$log")
  doctor_exit=$(sed -n 's/^## doctor exit: //p' "$log")
  doctor_ok=no
  # Doctor must run to its end (exit 0, or 1 for the expected FAILs: not signed in, no server).
  if grep -q '^\[ OK \] Computer type: Linux' "$log" && { [ "$doctor_exit" = 0 ] || [ "$doctor_exit" = 1 ]; }; then doctor_ok=yes; fi
  doctor_summary=$(sed -n 's/^\[ *\([A-Z]*\) *\] .*/\1/p' "$log" | sort | uniq -c |
    awk '{ printf "%s%s %s", (NR > 1 ? ", " : ""), $1, $2 }')
  keychain=$(sed -n 's/^\[\(....\)\] Keychain: .*/\1/p' "$log" | tr -d ' ')
  result="pass"
  if [ "$install_ok" != yes ] || [ "$got_version" != "$version" ] || [ "$doctor_ok" != yes ]; then result="FAIL"; failed=1; fi
  echo "| $dev | $os | $ssl | $fetch, $result | $install_ok ($user) | $got_version | ran (exit $doctor_exit): $doctor_summary; keychain $keychain |" >>"$out/results.md"
  say "$dev: $result (log: $log)"
done

# Windows PowerShell 5.1: static compatibility of install.ps1, plus a control that must fail.
cat >"$out/pssa.ps1" <<EOF
\$settings = @{
  IncludeRules = @('PSUseCompatibleSyntax', 'PSUseCompatibleCommands', 'PSUseCompatibleTypes')
  Rules = @{
    PSUseCompatibleSyntax = @{ Enable = \$true; TargetVersions = @('5.1', '7.0') }
    PSUseCompatibleCommands = @{ Enable = \$true; TargetProfiles = @('$PS51_PROFILE') }
    PSUseCompatibleTypes = @{ Enable = \$true; TargetProfiles = @('$PS51_PROFILE') }
  }
}
foreach (\$f in '/work/install.ps1', '/work/control.ps1') {
  \$r = @(Invoke-ScriptAnalyzer -Path \$f -Settings \$settings)
  "## \$([IO.Path]::GetFileName(\$f)): \$(\$r.Count) finding(s)"
  \$r | ForEach-Object { "   line \$(\$_.Line): \$(\$_.Message)" }
}
EOF
printf '%s\n' '$x = $null ?? 1' 'Invoke-WebRequest -Uri "https://example.org" -SkipHttpErrorCheck' \
  '$t = [System.Text.Json.JsonSerializer]' >"$out/control.ps1"
pssa="pc-e14s4-pssa-$run_id"
containers+=("$pssa")
docker run --rm --name "$pssa" --network none -v "$here/install.ps1:/work/install.ps1:ro" \
  -v "$out/control.ps1:/work/control.ps1:ro" -v "$out/pssa.ps1:/work/pssa.ps1:ro" \
  pc-e14s4-pwsh-pssa pwsh -NoProfile -File /work/pssa.ps1 >"$out/logs/ps51-static.log" 2>&1 || true
ps_install=$(sed -n 's/^## install.ps1: \([0-9]*\) finding.*/\1/p' "$out/logs/ps51-static.log")
ps_control=$(sed -n 's/^## control.ps1: \([0-9]*\) finding.*/\1/p' "$out/logs/ps51-static.log")
ps_result=pass
if [ "$ps_install" != 0 ] || [ -z "$ps_control" ] || [ "$ps_control" -lt 3 ]; then ps_result=FAIL; failed=1; fi
{
  echo ""
  echo "Windows PowerShell 5.1 (static, PSScriptAnalyzer $PSSA_VERSION, profile Windows 10 Pro 17763 / PS 5.1): install.ps1 ${ps_install:-?} findings; control script ${ps_control:-?} findings (must be 3): $ps_result"
} >>"$out/results.md"
say "PowerShell 5.1 static check: $ps_result (log: $out/logs/ps51-static.log)"

echo ""
cat "$out/results.md"
[ "$failed" = 0 ] || { echo "Device matrix FAILED" >&2; exit 1; }
echo ""
echo "Device matrix passed for Creator $version."
