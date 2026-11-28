"""Score one scripted build-task run: did the files land, did the edit stick, which tools ran?

Usage: check.py <sandbox dir> <stream-json log> <provider label> [<gateway usage log> <first line>]
       -> one JSON line (capability row). With the usage log, the row also counts which
       upstream served each model request of this run (a key pool should show every key).
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

box, log, label = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
served_by: Counter[str] = Counter()
if len(sys.argv) > 5 and Path(sys.argv[4]).exists():
    for line in Path(sys.argv[4]).read_text().splitlines()[int(sys.argv[5]):]:
        u = json.loads(line)
        if u.get("path") == "/v1/messages" and u.get("upstream"):
            served_by[u["upstream"]] += 1
tools: Counter[str] = Counter()
stream_events = 0
result: dict = {}
for line in log.read_text().splitlines():
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if ev.get("type") == "stream_event":
        stream_events += 1
    elif ev.get("type") == "assistant":
        for block in ev["message"].get("content", []):
            if block.get("type") == "tool_use":
                tools[block["name"]] += 1
    elif ev.get("type") == "result":
        result = ev

greeting_ok = False
if (box / "hello.py").exists():
    probe = subprocess.run([sys.executable, "-c", "import hello; print(hello.greet('x'))"], cwd=box, capture_output=True, text=True, timeout=20)
    greeting_ok = probe.stdout.strip() == "Hello, x! Welcome to the build."
row = {
    "provider": label,
    "passed": bool(greeting_ok and result.get("subtype") == "success"),
    "file_written": (box / "hello.py").exists(),
    "edit_applied": greeting_ok,
    "tools_used": dict(tools),
    "ran_commands": tools.get("Bash", 0) > 0,
    "streamed_events": stream_events,
    "turns": result.get("num_turns"),
    "duration_s": round((result.get("duration_ms") or 0) / 1000, 1),
    "final_text_ok": "BUILD-TASK-COMPLETE" in (result.get("result") or ""),
    "result_subtype": result.get("subtype"),
}
if served_by:
    row["served_by"] = dict(served_by)
print(json.dumps(row))
