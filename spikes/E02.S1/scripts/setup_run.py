"""Create a fresh run directory: throwaway secrets, builder state, gateway configs, device files.

Nothing here is a real credential: the mock "API keys", the pepper and the builder
token are random values generated per run, kept under $PC_RUN (outside the repo).
"""

from __future__ import annotations

import json
import os
import secrets
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gateway.auth import hash_token  # noqa: E402

run = Path(os.environ["PC_RUN"])
for sub in ("secrets", "logs", "device", "work", "home", "claude-config"):
    (run / sub).mkdir(parents=True, exist_ok=True)

sec = run / "secrets"
for name in ("builder_token_pepper", "mock_key_primary", "mock_key_fallback", "mock_key_openai", "litellm_master_key"):
    f = sec / name
    if not f.exists():
        f.write_text(("sk-litellm-" if name == "litellm_master_key" else "") + secrets.token_hex(16))
        f.chmod(0o600)
pepper = (sec / "builder_token_pepper").read_text().strip()

device_token = run / "device" / "builder_token"
if not device_token.exists():
    device_token.write_text("pcb_" + secrets.token_hex(16))
    device_token.chmod(0o600)
token = device_token.read_text().strip()

now = datetime.now(UTC)
state = {
    "events": {"demo": {"name": "PathCreators Demo Hack", "window_start": (now - timedelta(hours=1)).isoformat(),
                        "window_end": (now + timedelta(hours=8)).isoformat(), "closed": False}},
    "teams": {"lumen": {"name": "Team Lumen", "event": "demo", "approved": True, "suspended": False, "quota_tokens": 5_000_000}},
    "builders": [{"id": "builder-ada", "team": "lumen", "active": True, "token_hmac": hash_token(pepper, token)}],
}
(run / "state.json").write_text(json.dumps(state, indent=2))

# Token helper: what Claude Code's apiKeyHelper runs. In Creator this reads the OS keychain.
helper = run / "device" / "token_helper.sh"
helper.write_text(f"#!/bin/sh\n# PathCreators spike token helper: prints the builder token (never an upstream key)\ncat '{device_token}'\n")
helper.chmod(helper.stat().st_mode | stat.S_IXUSR)

print(f"run dir ready: {run}")
