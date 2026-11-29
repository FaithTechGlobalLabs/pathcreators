"""The fake Anthropic upstream for the E10.S4 demo (``tests/db/test_creator_commands_demo.py``).

It is ``tests.gateway.fakes.anthropic_upstream`` (same wire format and request log) with three
scripted "model" turns that follow what Claude Code actually sends it, so the real CLI runs
every tool:

**/inspire <topic>**: recognised by the ``inspire`` skill's own text reaching the model ("how
real apps handle: **<topic>**"), so it plays only if Claude Code expanded the plugin's skill:

1. ``Read`` ``docs/PLAN.md`` in the session's folder (the skill's step 1);
2. ``search_flows`` and 3. ``search_screens`` on the design gateway's MCP server, with the
   topic (the skill's step 2 for a journey);
4. a reply that lists what the gateway returned and applies it to the team's plan.

**Apply the first suggestion** (``add the first suggestion`` in the latest user text): ``Read``
then ``Edit`` ``app/page.html``.

**Put it live** (``commit and push my changes``): ``Skill`` (``faithtech:faithtech``), ``Read``
of the skill's ``ship.md``, then the commands it gives: ``git add``, ``git commit``, ``git push
origin main`` and the deploy follow command, which the script takes from ``ship.md`` itself
(so a skill that stops saying how to follow the deploy fails the demo). Then a reply quoting
what that command printed.

Every request body is appended to ``--bodies`` (fake, generated values only; a temp folder).

    python -m tests.fakes.commands_upstream --port P --key-file KEYFILE --log LOG --bodies BODIES
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from tests.gateway.fakes import anthropic_upstream as upstream
from tests.gateway.fakes.scenario import Conversation, Step, ToolCall, next_step

SERVER = "pathcreators-design"
FLOWS = f"mcp__{SERVER}__search_flows"
SCREENS = f"mcp__{SERVER}__search_screens"
SKILL = "faithtech:faithtech"
TOPIC = re.compile(r"how real apps handle: \*\*([^*\n]+)\*\*")
BASE_DIR = re.compile(r"Base directory for this skill: ([^\n]+)")
WORKDIR = re.compile(r"Primary working directory: ([^\n]+)")
# A line of its own in ship.md (Read numbers each line: "59\t   creator ...").
FOLLOW = re.compile(r"^\s*(?:\d+[\t→])?\s*(creator deploy-status --wait)\s*$", re.MULTILINE)
RESULT_LINE = re.compile(r"^\d+\. (.+?)(?: \(image below\))?$", re.MULTILINE)
APPLY = "add the first suggestion"
SHIP = "commit and push my changes"
OLD_HEADING = "<h1>Hello from $team</h1>"
NEW_HEADING = (
    '<h1>Share a prayer request</h1>\n      <p class="step">Step 1 of 3: what would you like'
    " us to pray for?</p>"
)
COMMIT_MESSAGE = "Welcome people with one question at a time"


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _find(pattern: re.Pattern[str], value: Any) -> str | None:
    found = pattern.search("\n".join(_strings(value)))
    return found.group(1).strip() if found else None


def tool_results(body: dict[str, Any]) -> list[str]:
    """The text of every tool result in the request, in order."""
    out = []
    for msg in body.get("messages", []):
        content = msg.get("content")
        if msg.get("role") != "user" or not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                out.append("\n".join(_strings(block.get("content"))))
    return out


def _paragraph_after(text: str, heading: str) -> str:
    _, _, rest = text.partition(heading)
    lines = [re.sub(r"^\s*\d+[\t→]", "", ln).strip() for ln in rest.splitlines()]  # Read's numbers
    return next((ln for ln in lines if ln and not ln.startswith("#")), "")


def _inspire(conv: Conversation, body: dict[str, Any], topic: str) -> Step:
    workdir = _find(WORKDIR, body) or "."
    steps = [
        Step(
            text="Your plan first.", tool=ToolCall("Read", {"file_path": f"{workdir}/docs/PLAN.md"})
        ),
        Step(text="Now real onboarding journeys.", tool=ToolCall(FLOWS, {"query": topic})),
        Step(text="And single screens.", tool=ToolCall(SCREENS, {"query": topic, "limit": 4})),
    ]
    n = conv.tool_results_after_last_text
    if n < len(steps):
        step = steps[n]
        if step.tool and step.tool.name not in conv.tool_names:
            return Step(text=f"The design tools aren't in this session ({step.tool.name}).")
        return step
    results = tool_results(body)
    plan, flows, screens = results[-3], results[-2], results[-1]
    who = _paragraph_after(plan, "## Who is it for?").rstrip(".") or "the people it is for"
    picks = (RESULT_LINE.findall(flows)[:2] + RESULT_LINE.findall(screens)[:2]) or ["(none)"]
    lines = "\n".join(f"- {p}" for p in picks)
    return Step(
        text=(
            f"Here is how real apps handle {topic} (from the PathCreators design gateway):\n"
            f"{lines}\n\n"
            f"How to apply it to your app, for {who}:\n"
            '1. One question per screen: start app/page.html with "What would you like us to'
            ' pray for?" and nothing else.\n'
            '2. A small "Step 1 of 3" line, so they know it is short.\n'
            "3. Say who reads the requests before they share anything personal.\n"
            "Inspiration only: we adapt the ideas, not their images or words.\n"
            "Shall I add the first one to the page?"
        )
    )


def _apply(conv: Conversation, body: dict[str, Any]) -> Step:
    workdir = _find(WORKDIR, body) or "."
    page = f"{workdir}/app/page.html"
    steps = [
        Step(tool=ToolCall("Read", {"file_path": page})),
        Step(
            tool=ToolCall(
                "Edit", {"file_path": page, "old_string": OLD_HEADING, "new_string": NEW_HEADING}
            )
        ),
    ]
    n = conv.tool_results_after_last_text
    if n < len(steps):
        return steps[n]
    return Step(text="Done: the page now asks one question first. Want to put it live?")


def _ship(conv: Conversation, body: dict[str, Any]) -> Step:
    def bash(command: str, description: str) -> Step:
        return Step(tool=ToolCall("Bash", {"command": command, "description": description}))

    n = conv.tool_results_after_last_text
    if n == 0:
        return Step(tool=ToolCall("Skill", {"skill": SKILL}))
    base = _find(BASE_DIR, body.get("messages", []))
    if n == 1:
        if base is None:
            return Step(text="I couldn't load the FaithTech skill.")
        return Step(tool=ToolCall("Read", {"file_path": f"{base}/ship.md"}))
    ship = tool_results(body)[-(n - 1)]  # the Read of ship.md
    follow = FOLLOW.search(ship)
    if follow is None:
        return Step(text="The skill doesn't say how to follow the deploy.")
    steps = [
        bash("git add app/page.html", "Stage the change"),
        bash(f'git commit -m "{COMMIT_MESSAGE}"', "Save the change with a short note"),
        bash("git push origin main", "Send it to the team and put it live"),
        bash(follow.group(1), "Follow the deploy until it is live"),
    ]
    k = n - 2
    if k < len(steps):
        return steps[k]
    printed = tool_results(body)[-1]
    if "is live at" in printed:
        line = next(ln for ln in printed.splitlines() if "is live at" in ln)
        return Step(text=f"It's live. {line.strip()} Who will you show it to first?")
    return Step(
        text=(
            "Your latest change didn't go live. Your previous version is still live, so nothing"
            f" is lost. Here is what the deploy said:\n{printed.strip()}"
        )
    )


def scripted(conv: Conversation, body: dict[str, Any]) -> Step:
    last = conv.user_texts[-1] if conv.user_texts else ""
    topic = TOPIC.search(last)
    if topic:
        return _inspire(conv, body, topic.group(1).strip())
    if APPLY in last.lower():
        return _apply(conv, body)
    if SHIP in last.lower() and "Skill" in conv.tool_names:
        return _ship(conv, body)
    return next_step(conv)


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--bodies", type=Path, required=True)
    args = parser.parse_args()

    build = upstream.conversation_from_messages

    def conversation(body: dict[str, Any]) -> Conversation:
        conv = build(body)
        conv.body = body  # type: ignore[attr-defined]
        return conv

    def step(conv: Conversation) -> Step:
        return scripted(conv, getattr(conv, "body", {}))

    # The fake looks both up in its module when a request comes in.
    vars(upstream).update(conversation_from_messages=conversation, next_step=step)

    app = upstream.create_app("commands-demo", args.key_file.read_text().strip(), args.log)
    bodies: Path = args.bodies

    async def keep(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/v1/messages":
            raw = await request.body()
            with bodies.open("a") as fh:
                fh.write(json.dumps(json.loads(raw)) + "\n")
        return await call_next(request)

    app.add_middleware(BaseHTTPMiddleware, dispatch=keep)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
