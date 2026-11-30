#!/usr/bin/env bash
# Times the two Creator installers for the pilot's M-2 (E15.S2.T2), on stand-in devices:
#
#   Daniel's stand-in: the real one-liner `curl -fsSL …/install.sh | sh` as an ordinary user in a
#     throwaway Ubuntu 24.04 container with no network but a busybox file server on its own
#     loopback (as cli/release/device-matrix.sh does), then `creator --version`.
#   Maya's stand-in:  the real one-liner `irm …/install.ps1 | iex` in PowerShell 7 on this
#     machine (sealed HOME and LOCALAPPDATA), served by a local file server. It downloads,
#     verifies and installs the Windows build; Windows PowerShell 5.1 itself needs a Windows
#     machine (go-live G-26, G-31).
#
#   backend/tests/pilot/time_installers.sh <release storage> <out.json>
#
# The release storage comes from `just release-dry-run` (.run/release-dry-run/storage). Both
# scripts are rendered by the API's own code, signed with the dry run's throwaway key.
# Everything it starts is named pc-e15s2-* and removed at the end; its files go to a fresh
# mktemp directory that is left in place.
set -euo pipefail

storage=$(cd "${1:?release storage}" && pwd)
out_json=${2:?output file}
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
current=$(sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p' "$storage/channel.json")
release="$storage/$current/creator"
work=$(mktemp -d "${TMPDIR:-/tmp}/pc-e15s2-installers.XXXXXX")
mkdir -p "$work/www/api/creator/download" "$work/home-maya/AppData/Local"
cp -L "$release"/creator_* "$release"/SHA256SUMS "$release"/SHA256SUMS.sig "$work/www/api/creator/download/"
key_b64=$(openssl pkey -pubin -in "$storage/../stage/public-key.pem" -outform DER 2>/dev/null | openssl base64 -A)

containers=()
pids=()
cleanup() {
  local c
  for c in "${containers[@]+"${containers[@]}"}"; do docker rm -f "$c" >/dev/null 2>&1 || true; done
  for c in "${pids[@]+"${pids[@]}"}"; do kill "$c" >/dev/null 2>&1 || true; done
  docker rmi pc-e15s2-ubuntu-24.04 >/dev/null 2>&1 || true
}
trap cleanup EXIT

render() { # url, script name, output
  (cd "$repo/backend" && PC_RELEASE_DIR="$storage" PC_KEY="$key_b64" PC_URL="$1" PC_NAME="$2" PC_OUT="$3" \
    uv run --frozen --quiet python - <<'PY'
import os
from pathlib import Path

from pathcreators.security.device.downloads import load_release, render_script, resolve_folder

release = load_release(resolve_folder(Path(os.environ["PC_RELEASE_DIR"]), "creator"))
assert release is not None
Path(os.environ["PC_OUT"]).write_text(render_script(
    release, os.environ["PC_NAME"], base_url=os.environ["PC_URL"],
    signing_key=os.environ["PC_KEY"], pinned_version=release.version))
PY
  )
}

now_ms() { python3 -c 'import time; print(int(time.time()*1000))'; }

# --- Daniel's stand-in: Ubuntu 24.04 in a container ------------------------------------------
port=$((20000 + $(od -An -N2 -tu2 /dev/urandom | tr -d ' ') % 20000))
render "http://127.0.0.1:$port" install.sh "$work/www/api/creator/install.sh"
chmod -R a+rX "$work/www"
docker build -q -t pc-e15s2-ubuntu-24.04 - >/dev/null <<'EOF'
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates curl openssl >/dev/null && rm -rf /var/lib/apt/lists/* && useradd -m builder
USER builder
EOF
fs="pc-e15s2-fs-$$"
containers+=("$fs")
docker run -d --rm --name "$fs" --network none -v "$work/www:/www:ro" \
  busybox:1.37@sha256:1487d0af5f52b4ba31c7e465126ee2123fe3f2305d638e7827681e7cf6c83d5e \
  httpd -f -p "127.0.0.1:$port" -h /www >/dev/null
dev="pc-e15s2-daniel-$$"
containers+=("$dev")
start=$(now_ms)
set +e
docker run --rm --name "$dev" --network "container:$fs" -e URL="http://127.0.0.1:$port" pc-e15s2-ubuntu-24.04 \
  sh -c 'curl -fsSL "$URL/api/creator/install.sh" | sh && "$HOME/.local/bin/creator" --version' >"$work/daniel.log" 2>&1
daniel_rc=$?
set -e
daniel_ms=$(( $(now_ms) - start ))

# --- Maya's stand-in: install.ps1 under PowerShell 7 on this machine -------------------------
port2=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
render "http://127.0.0.1:$port2" install.ps1 "$work/www/api/creator/install.ps1"
python3 -m http.server "$port2" --bind 127.0.0.1 --directory "$work/www" >"$work/http.log" 2>&1 &
pids+=($!)
for _ in $(seq 1 50); do curl -fsS -o /dev/null "http://127.0.0.1:$port2/api/creator/install.ps1" 2>/dev/null && break; sleep 0.1; done
start=$(now_ms)
set +e
HOME="$work/home-maya" PROCESSOR_ARCHITECTURE=AMD64 LOCALAPPDATA="$work/home-maya/AppData/Local" \
  pwsh -NoProfile -NonInteractive -Command "irm http://127.0.0.1:$port2/api/creator/install.ps1 | iex" >"$work/maya.log" 2>&1
maya_rc=$?
set -e
maya_ms=$(( $(now_ms) - start ))
installed=$(ls "$work/home-maya/AppData/Local/Programs/PathCreators" 2>/dev/null | tr "\n" " " || true)

python3 - "$out_json" "$daniel_rc" "$daniel_ms" "$maya_rc" "$maya_ms" "$work" "$installed" "$current" <<'PY'
import json, sys
out, d_rc, d_ms, m_rc, m_ms, work, installed, version = sys.argv[1:]
def tail(name):
    with open(f"{work}/{name}.log") as f:
        return f.read().strip().splitlines()[-3:]
json.dump({
    "version": version,
    "daniel": {"device": "Ubuntu 24.04 container (Daniel's macOS stand-in), install.sh one-liner",
               "exit": int(d_rc), "seconds": int(d_ms) / 1000, "tail": tail("daniel")},
    "maya": {"device": "PowerShell 7 on this Mac (Maya's Windows 5.1 stand-in), install.ps1 one-liner",
             "exit": int(m_rc), "seconds": int(m_ms) / 1000, "installed": installed.split(),
             "tail": tail("maya")},
    "work": work,
}, open(out, "w"), indent=2)
PY
cat "$out_json"
