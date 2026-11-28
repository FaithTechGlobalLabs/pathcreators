"""SIGKILL a mock upstream while it is streaming a response (genuinely mid-stream).

Tails the mock's request log (it writes one line when a request arrives, before it
starts streaming). On the Nth request that will answer with a tool call, waits
--delay seconds (inside the slow-streamed response) and SIGKILLs the process via
kill_upstream.sh, so uvicorn cannot finish the in-flight response.

Usage: kill_mid_stream.py --name primary --log $PC_RUN/logs/upstream-primary.jsonl [--nth 1] [--delay 2.2]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True, help="process name in $PC_RUN/pids")
    p.add_argument("--log", type=Path, required=True, help="the mock's request log")
    p.add_argument("--nth", type=int, default=1, help="kill during the Nth tool-call response")
    p.add_argument("--delay", type=float, default=2.2, help="seconds after the request arrived")
    p.add_argument("--timeout", type=float, default=180)
    a = p.parse_args()
    offset = a.log.stat().st_size if a.log.exists() else 0
    seen, deadline, buf = 0, time.time() + a.timeout, b""
    while time.time() < deadline:
        if a.log.exists() and a.log.stat().st_size > offset:
            with a.log.open("rb") as fh:
                fh.seek(offset)
                data = fh.read()
            offset += len(data)
            buf += data
            *lines, buf = buf.split(b"\n")
            for line in lines:
                entry = json.loads(line)
                if entry.get("path") == "/v1/messages" and entry.get("stream") and (entry.get("reply") or {}).get("tool"):
                    seen += 1
                    if seen == a.nth:
                        time.sleep(max(0.0, a.delay - (time.time() - entry["ts"])))
                        subprocess.run([str(HERE / "kill_upstream.sh"), a.name, "-KILL"], check=False)
                        print(f"  [kill_mid_stream] SIGKILLed '{a.name}' {a.delay:.1f} s into its response to tool step "
                              f"'{entry['reply']['tool']}' (request #{seen} with a tool call)", flush=True)
                        return
        time.sleep(0.05)
    sys.exit(f"kill_mid_stream: no matching request on {a.log} within {a.timeout:.0f} s")


if __name__ == "__main__":
    main()
