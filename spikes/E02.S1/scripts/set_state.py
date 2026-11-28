"""Flip the demo event/team state live (stands in for the console): set_state.py <action>
actions: reset | close-event | exhaust-quota | suspend-team | suspend-builder"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

p = Path(os.environ["PC_RUN"]) / "state.json"
s = json.loads(p.read_text())
team, event, builder = s["teams"]["lumen"], s["events"]["demo"], s["builders"][0]
action = sys.argv[1]
if action == "reset":
    event["closed"], team["suspended"], builder["active"] = False, False, True
    team.pop("used_tokens_baseline", None)
elif action == "close-event":
    event["closed"] = True
elif action == "exhaust-quota":
    team["used_tokens_baseline"] = team["quota_tokens"]
elif action == "suspend-team":
    team["suspended"] = True
elif action == "suspend-builder":
    builder["active"] = False
else:
    sys.exit(f"unknown action {action}")
p.write_text(json.dumps(s, indent=2))
print(f"state: {action}")
