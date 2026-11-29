"""Scripted "model" for the fake upstream (copied from the E02.S1 spike).

The mock never thinks: it reads a directive the test prompt embeds in the user
turn and plays the matching script, one step per model request. A step is
either a tool call (which Claude Code really executes) or the final text.

Directives (anywhere in the latest user text, one per prompt):

  MOCK:WRITE path=<abs path> content=<text up to end of line>
  MOCK:BASH cmd=<shell command up to end of line>
  MOCK:LONG steps=<n> dir=<abs dir>        n Bash steps, then a Write; pair with slow streaming
  MOCK:BUILD dir=<abs dir>                 the scripted build task (Write, Bash, Read, Edit, Bash)
  MOCK:MCP tool=<tool name> query=<text up to end of line>
                                           one call of an MCP tool (``{"query": ...}``), then a
                                           reply quoting what the tool returned

Progress through a script = number of tool_result blocks the client has sent
back since that user text. That keeps the mock stateless, so a restarted or
different upstream (failover!) continues the same script seamlessly.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any

DIRECTIVE_RE = re.compile(r"MOCK:(WRITE|BASH|LONG|BUILD|MCP)\b([^\n]*)")


@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]


@dataclass
class Step:
    text: str = ""
    tool: ToolCall | None = None


@dataclass
class Conversation:
    """Neutral view of a request, built by each mock from its own wire format."""

    user_texts: list[str] = field(default_factory=list)  # in order, text of each user turn
    tool_results_after_last_text: int = 0
    tool_names: set[str] = field(default_factory=set)
    system_text: str = ""
    last_tool_result: str = ""  # text of the latest tool_result block (MOCK:MCP quotes it)


def _kv(arg: str) -> dict[str, str]:
    """Parse `key=value` pairs; the last key (content/cmd) swallows the rest of the line."""
    out: dict[str, str] = {}
    for greedy in ("content", "cmd", "query"):
        marker = f"{greedy}="
        if marker in arg:
            head, _, tail = arg.partition(marker)
            out[greedy] = tail.strip()
            arg = head
    for tok in shlex.split(arg):
        if "=" in tok:
            k, _, v = tok.partition("=")
            out[k] = v
    return out


BUILD_HELLO_V1 = (
    'def greet(name):\n    return f"Hello, {name}!"\n\n\n'
    'if __name__ == "__main__":\n    print(greet("PathCreators"))\n'
)
BUILD_CHECK = (
    "python3 -c 'import hello; "
    'assert hello.greet("x").endswith("Welcome to the build."); print("BUILD-TASK-OK")\''
)


def _script(kind: str, args: dict[str, str], conv: Conversation | None = None) -> list[Step]:
    if kind == "MCP":
        result = (conv.last_tool_result if conv else "").strip()
        return [
            Step(
                text="Let me look for inspiration.",
                tool=ToolCall(args["tool"], {"query": args.get("query", "")}),
            ),
            Step(text=f"The design gateway answered:\n{result[:1500]}"),
        ]
    if kind == "WRITE":
        return [
            Step(
                text="I'll write that file.",
                tool=ToolCall(
                    "Write", {"file_path": args["path"], "content": args.get("content", "") + "\n"}
                ),
            ),
            Step(text=f"Done. I wrote {args['path']}."),
        ]
    if kind == "BASH":
        return [
            Step(
                text="Running it.",
                tool=ToolCall(
                    "Bash", {"command": args["cmd"], "description": "Run the requested command"}
                ),
            ),
            Step(text="Command finished."),
        ]
    if kind == "LONG":
        n = int(args.get("steps", "5"))
        d = args["dir"]
        steps = [
            Step(
                text=f"Long-session step {i + 1} of {n}.",
                tool=ToolCall(
                    "Bash",
                    {
                        "command": f"echo step-{i + 1} $(date +%T) >> {d}/long.log",
                        "description": f"Long-session step {i + 1}",
                    },
                ),
            )
            for i in range(n)
        ]
        steps.append(
            Step(
                text="Writing the summary.",
                tool=ToolCall(
                    "Write",
                    {"file_path": f"{d}/long-done.txt", "content": f"completed {n} steps\n"},
                ),
            )
        )
        steps.append(Step(text=f"Long session finished: {n} steps."))
        return steps
    if kind == "BUILD":
        d = args["dir"]
        f = f"{d}/hello.py"
        return [
            Step(
                text="Creating hello.py.",
                tool=ToolCall("Write", {"file_path": f, "content": BUILD_HELLO_V1}),
            ),
            Step(
                text="Running it.",
                tool=ToolCall("Bash", {"command": f"python3 {f}", "description": "Run hello.py"}),
            ),
            Step(text="Reading it back before editing.", tool=ToolCall("Read", {"file_path": f})),
            Step(
                text="Making the greeting warmer.",
                tool=ToolCall(
                    "Edit",
                    {
                        "file_path": f,
                        "old_string": 'return f"Hello, {name}!"',
                        "new_string": 'return f"Hello, {name}! Welcome to the build."',
                    },
                ),
            ),
            Step(
                text="Adding a test and running it.",
                tool=ToolCall(
                    "Bash",
                    {
                        "command": f"cd {d} && {BUILD_CHECK}",
                        "description": "Check the edit",
                    },
                ),
            ),
            Step(text="BUILD-TASK-COMPLETE: hello.py written, run, edited and verified."),
        ]
    return [Step(text="ok")]


def next_step(conv: Conversation) -> Step:
    latest = conv.user_texts[-1] if conv.user_texts else ""
    m = DIRECTIVE_RE.search(latest)
    if not m:
        snippet = " ".join(latest.split())[:80]
        return Step(text=f"Mock upstream reply. You said: {snippet}")
    kind, arg = m.group(1), m.group(2)
    steps = _script(kind, _kv(arg), conv)
    idx = min(conv.tool_results_after_last_text, len(steps) - 1)
    step = steps[idx]
    if step.tool and step.tool.name not in conv.tool_names:
        # Auxiliary request (title generation etc.) that carries the prompt but no tools.
        return Step(text="Mock auxiliary reply.")
    return step
