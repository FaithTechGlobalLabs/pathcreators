"""Keeps the E10.S4 Creator commands wired to what they rely on (CRT-03, CRT-04):

* ``/inspire`` (``creator-plugin/skills/inspire``) is allowed exactly the design gateway's two
  tools, under the MCP server name ``creator setup`` registers, and they are the tools the
  gateway serves;
* the FaithTech skill's put-it-live steps run ``creator deploy-status --wait`` and quote what it
  really prints;
* the skill descriptions still send each kind of request to the right skill.

The end-to-end demo with the real Claude Code is ``tests/db/test_creator_commands_demo.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pathcreators.design_gateway.server import tool_definitions
from pathcreators.team_context.gateway_mcp import tool_definitions as team_tools
from tests.unit.test_faithtech_skill_trigger import candidates, frontmatter, pick

REPO = Path(__file__).resolve().parents[3]
INSPIRE = REPO / "creator-plugin" / "skills" / "inspire" / "SKILL.md"
SHIP = REPO / "skill" / "faithtech" / "ship.md"
DEPLOYS_GO = REPO / "cli" / "internal" / "deploys" / "deploys.go"
DEPLOY_CMD_GO = REPO / "cli" / "cmd" / "deploy_status.go"
DESIGN_STEP_GO = REPO / "cli" / "internal" / "setup" / "steps" / "design_mcp.go"


def flat(text: str) -> str:
    return " ".join(text.split())


def test_inspire_may_use_exactly_the_design_gateways_tools() -> None:
    meta = frontmatter(INSPIRE)
    assert meta["name"] == "inspire"
    assert meta.get("disable-model-invocation") != "true", "Claude may offer it too"
    server = re.search(r'DesignServerName = "([^"]+)"', DESIGN_STEP_GO.read_text())
    assert server is not None
    served = {t.name for t in tool_definitions(10)}
    assert served == {"search_screens", "search_flows"}
    allowed = {t.strip() for t in meta["allowed-tools"].split(",")}
    # The two searches, and the team profile for step 1 (E10.S2's tools on the same server).
    team = {t.name for t in team_tools()}
    assert "team_profile" in team
    assert allowed == {f"mcp__{server.group(1)}__{name}" for name in served | {"team_profile"}}
    body = INSPIRE.read_text()
    assert "$ARGUMENTS" in body, "the topic reaches the instructions"
    for name in served:
        assert f"`{name}`" in body
    # Inspiration only (the gateway's own licence line says the same).
    assert "Never copy these apps' images, logos or words" in flat(body)
    assert "creator setup" in body
    assert "design quota reached" in body


def test_the_put_it_live_steps_use_deploy_status_and_quote_it() -> None:
    ship = flat(SHIP.read_text())
    assert "creator deploy-status --wait" in ship
    assert '"Commit and push my changes" or "put it live" means all of it' in ship
    printed = flat(DEPLOYS_GO.read_text())
    for quoted in ("is live at", "didn't go live"):
        assert quoted in ship
        assert quoted in printed, f"deploys.go no longer prints {quoted!r}: fix ship.md"
    command = DEPLOY_CMD_GO.read_text()
    assert '"timeout", 10*time.Minute' in command
    assert "still going after 10 minutes" in ship
    assert "0 live (or, without --wait, answered), 1 didn't go live, 2 still" in command
    assert "exitCouldNotCheck = 3" in command
    assert "Exit 3: it couldn't check" in ship
    assert "never that the change failed" in ship
    for code in ("(exit 0)", "(exit 1)", "Exit 2", "Exit 3"):
        assert code in ship


@pytest.mark.parametrize(
    ("prompt", "skill"),
    [
        ("Show me some onboarding inspiration", "inspire"),
        ("Can I see design examples for a donation form?", "inspire"),
        ("Please commit and push my changes", "faithtech"),
        ("Put it live", "faithtech"),
        ("My deploy failed, what now?", "faithtech"),
    ],
)
def test_each_request_goes_to_the_right_skill(prompt: str, skill: str) -> None:
    assert pick(prompt, candidates()) == skill
