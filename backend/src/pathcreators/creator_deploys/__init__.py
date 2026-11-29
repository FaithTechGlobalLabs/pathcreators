"""The team's deploys, for Creator and Claude Code (E10.S4, CRT-03, CRT-04).

When a builder asks Claude to put a change live ("commit and push my changes"), the FaithTech
skill commits, pushes, then follows the deploy of that commit with ``creator deploy-status
--wait`` until it is live, or explains why it isn't. That command reads
``GET /api/creator/deploys`` (builder token): the same view the team page shows (E07.S4,
``deployments.service.team_deployments``): the app's address, the live deploy, the latest one
and the recent ones, each with its commit, status, message and log link.

``service.builder_deployments`` is the one entry point. The PathCreators MCP server (E10.S2)
should call it for its deploy-status tool, so Claude gets the same answer either way.

The route is ``pathcreators/api/creator_deploys.py``.
"""
