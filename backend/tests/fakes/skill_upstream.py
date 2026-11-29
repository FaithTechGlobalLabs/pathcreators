"""The fake Anthropic upstream for the E09.S1 FaithTech skill demo.

It is ``tests.gateway.fakes.anthropic_upstream`` (same wire format, same request log) with two
scripted "model" turns added, so the test can see Claude Code load the skill and follow it:

**Where do I start** (``where do i start`` in the latest user text, the ``Skill`` tool offered):

1. the model calls ``Skill`` with ``faithtech:faithtech``;
2. Claude Code answers with ``SKILL.md`` and its base directory, and the model reads
   ``idea.md`` from there with ``Read`` (progressive disclosure);
3. it replies with the purpose question.

**Put it live** (``put it live`` in the latest user text): one small build-and-ship step, the
way ``build.md`` and ``ship.md`` describe it, in the session's working folder (the team repo):

1. ``Skill`` (``faithtech:faithtech``);
2. ``Read`` ``app/page.html``, then ``Edit`` its heading to ``NEW_HEADING``;
3. ``Bash`` ``git add app/page.html``, ``git commit -m COMMIT_MESSAGE``, ``git push origin main``
   (the builder has said yes: the test allows exactly these);
4. a short reply.

Any other prompt plays the usual scenarios (``MOCK:...`` directives, else a short reply).
Every request body is appended to ``--bodies`` (fake, generated values only; a temp folder).

    python -m tests.fakes.skill_upstream --port P --key-file KEYFILE --log LOG --bodies BODIES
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

SKILL = "faithtech:faithtech"
START = "where do i start"
SHIP = "put it live"
# Paths may hold spaces: everything up to the end of the line.
BASE_DIR = re.compile(r"Base directory for this skill: ([^\n]+)")
WORKDIR = re.compile(r"Primary working directory: ([^\n]+)")
REPLY = "Let's start with the people. Who is this for, and why does it matter to them?"
OLD_HEADING = "<h1>Hello from $team</h1>"
NEW_HEADING = "<h1>Lamplight prayer wall</h1>"
COMMIT_MESSAGE = "Show our prayer wall's name on the home page"
SHIPPED = "That's pushed to main, so it's going live now. Who will you show it to first?"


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


def _start(conv: Conversation, body: dict[str, Any]) -> Step:
    if conv.tool_results_after_last_text == 0:
        return Step(tool=ToolCall("Skill", {"skill": SKILL}))
    base = _find(BASE_DIR, body.get("messages", []))
    if conv.tool_results_after_last_text == 1 and "Read" in conv.tool_names and base:
        return Step(tool=ToolCall("Read", {"file_path": f"{base}/idea.md"}))
    return Step(text=REPLY)


def _ship(conv: Conversation, body: dict[str, Any]) -> Step:
    workdir = _find(WORKDIR, body)
    if workdir is None:
        return Step(text="I can't tell which folder your team's code is in.")
    page = f"{workdir}/app/page.html"

    def bash(command: str, description: str) -> Step:
        return Step(tool=ToolCall("Bash", {"command": command, "description": description}))

    steps = [
        Step(tool=ToolCall("Skill", {"skill": SKILL})),
        Step(tool=ToolCall("Read", {"file_path": page})),
        Step(
            tool=ToolCall(
                "Edit", {"file_path": page, "old_string": OLD_HEADING, "new_string": NEW_HEADING}
            )
        ),
        bash("git add app/page.html", "Stage the new heading"),
        bash(f'git commit -m "{COMMIT_MESSAGE}"', "Save the change with a short note"),
        bash("git push origin main", "Send it to the team and put it live"),
    ]
    n = conv.tool_results_after_last_text
    return steps[n] if n < len(steps) else Step(text=SHIPPED)


def scripted(conv: Conversation, body: dict[str, Any]) -> Step:
    last = conv.user_texts[-1].lower() if conv.user_texts else ""
    if "Skill" in conv.tool_names and START in last:
        return _start(conv, body)
    if "Skill" in conv.tool_names and SHIP in last:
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

    # The fake picks each step from the conversation it builds from the request; keep the
    # request with it, so the script can read what Claude Code sent back.
    build = upstream.conversation_from_messages

    def conversation(body: dict[str, Any]) -> Conversation:
        conv = build(body)
        conv.body = body  # type: ignore[attr-defined]
        return conv

    def step(conv: Conversation) -> Step:
        return scripted(conv, getattr(conv, "body", {}))

    # The fake looks both up in its module when a request comes in.
    vars(upstream).update(conversation_from_messages=conversation, next_step=step)

    app = upstream.create_app("skill-demo", args.key_file.read_text().strip(), args.log)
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
