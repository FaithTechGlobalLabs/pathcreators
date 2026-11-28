"""How do gateway denials look to a builder in Claude Code, and does Claude Code retry them?

Starts three extra gateways (same mock upstream) that answer denials with different HTTP
statuses (401/403 default, all-429, all-400), each with x-should-retry: false. Then runs the
real `claude -p` once per (variant, case) in parallel and records: message shown, exit
code, seconds until Claude Code gave up, and how many requests reached the gateway.

Needs the stack from start_stack.sh (for the primary mock and the egress trap).
Usage: python scripts/error_matrix.py   -> $PC_RUN/logs/error-matrix.jsonl
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

SPIKE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SPIKE))
from gateway.auth import hash_token  # noqa: E402

RUN = Path(os.environ.get("PC_RUN", "/tmp/claude-1000/pc-E02.S1/run"))
ERR = RUN / "err"
ERR.mkdir(parents=True, exist_ok=True)
PRIMARY = int(os.environ.get("PORT_PRIMARY", "58611"))
DENIALS = ["no_token", "bad_token", "builder_suspended", "team_not_approved", "team_suspended", "window_not_open", "event_closed", "quota_exhausted"]
POLICY = [d for d in DENIALS if d not in ("no_token", "bad_token")]
VARIANTS = {
    "v-401-403": (58615, {**{d: 401 for d in ("no_token", "bad_token")}, **{d: 403 for d in POLICY}}),  # the "obvious" mapping
    "v-429": (58616, {d: 429 for d in DENIALS}),
    "v-400": (58617, {d: 400 for d in DENIALS}),
    "v-chosen": (58619, {}),  # gateway default after this spike: 401 token problems, 429 policy denials
}
CASES = ["ok", "bad_token", "quota_exhausted", "team_suspended", "event_closed", "helper_fails"]
TIMEOUT = int(os.environ.get("PC_MATRIX_TIMEOUT", "480"))


def build_state() -> dict[str, str]:
    pepper = (RUN / "secrets" / "builder_token_pepper").read_text().strip()
    now = datetime.now(UTC)
    win = {"window_start": (now - timedelta(hours=1)).isoformat(), "window_end": (now + timedelta(hours=8)).isoformat()}
    tokens = {c: "pcb_" + secrets.token_hex(12) for c in CASES}
    state = {
        "events": {"open": {"name": "Demo Hack", **win, "closed": False}, "closed": {"name": "Demo Hack", **win, "closed": True}},
        "teams": {
            "ok": {"name": "Team OK", "event": "open", "approved": True, "quota_tokens": 10**9},
            "quota_exhausted": {"name": "Team Q", "event": "open", "approved": True, "quota_tokens": 100, "used_tokens_baseline": 100},
            "team_suspended": {"name": "Team S", "event": "open", "approved": True, "suspended": True, "quota_tokens": 10**9},
            "event_closed": {"name": "Team C", "event": "closed", "approved": True, "quota_tokens": 10**9},
        },
        "builders": [{"id": f"b-{c}", "team": c, "active": True, "token_hmac": hash_token(pepper, t)} for c, t in tokens.items() if c in ("ok", "quota_exhausted", "team_suspended", "event_closed")],
    }
    (ERR / "state.json").write_text(json.dumps(state, indent=2))
    for c, t in tokens.items():
        tok = ERR / f"token-{c}"
        tok.write_text(t)
        helper = ERR / f"helper-{c}.sh"
        if c == "helper_fails":  # what Creator's helper should do when it has no valid token
            helper.write_text("#!/bin/sh\necho 'PathCreators: not signed in. Run creator login.' >&2\nexit 1\n")
        else:
            helper.write_text(f"#!/bin/sh\ncat '{tok}'\n")
        helper.chmod(0o755)
    return tokens


def start_gateways() -> list[subprocess.Popen]:
    procs = []
    for name, (port, overrides) in VARIANTS.items():
        cfg = ERR / f"{name}.yaml"
        cfg.write_text(json.dumps({
            "secrets_dir": str(RUN / "secrets"), "state_file": str(ERR / "state.json"), "usage_log": str(ERR / f"{name}.usage.jsonl"),
            "denial_status": overrides,
            "policy": {"tiers": [["primary"]], "allowed_models": ["*"]},
            "upstreams": [{"id": "primary", "type": "anthropic", "base_url": f"http://127.0.0.1:{PRIMARY}", "credential_ref": "mock_key_primary"}],
        }))
        (ERR / f"{name}.usage.jsonl").write_text("")
        procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "gateway.app:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                                      cwd=SPIKE, env=dict(os.environ, PC_GATEWAY_CONFIG=str(cfg)), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(3)
    return procs


def run_case(variant: str, case: str) -> dict:
    port = VARIANTS[variant][0]
    t0 = time.time()
    env = dict(os.environ, PC_BASE_URL=f"http://127.0.0.1:{port}")
    try:
        p = subprocess.run([str(SPIKE / "scripts" / "claude_safe.sh"), f"err-{variant}-{case}", "-p", "hello", "--output-format", "json",
                            "--settings", json.dumps({"apiKeyHelper": str(ERR / f"helper-{case}.sh")})],
                           env=env, capture_output=True, text=True, timeout=TIMEOUT)
        out, code = p.stdout, p.returncode
        stderr = p.stderr[-300:]
    except subprocess.TimeoutExpired as e:
        out, code, stderr = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), "timeout", ""
    secs = round(time.time() - t0, 1)
    usage = [json.loads(line) for line in (ERR / f"{variant}.usage.jsonl").read_text().splitlines() if line.strip()]
    n = sum(1 for u in usage if u.get("path") == "/v1/messages" and u.get("outcome") == case)
    try:
        r = json.loads(out)
        shown, subtype = r.get("result"), r.get("subtype")
    except ValueError:
        shown, subtype = out[-300:], None
    return {"variant": variant, "case": case, "exit": code, "seconds": secs, "gateway_requests": n, "subtype": subtype, "shown_to_builder": shown, "stderr": stderr}


def main() -> None:
    build_state()
    procs = start_gateways()
    try:
        jobs = [(v, c) for v in VARIANTS for c in CASES]
        with cf.ThreadPoolExecutor(len(jobs)) as ex:
            rows = list(ex.map(lambda vc: run_case(*vc), jobs))
    finally:
        for p in procs:
            p.send_signal(signal.SIGTERM)
    out = RUN / "logs" / "error-matrix.jsonl"
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    for r in rows:
        print(f"{r['variant']:10} {r['case']:16} exit={r['exit']!s:7} {r['seconds']:6}s requests={r['gateway_requests']:3}  {str(r['shown_to_builder'])[:140]}")


if __name__ == "__main__":
    main()
