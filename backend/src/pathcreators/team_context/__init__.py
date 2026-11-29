"""Claude knows the team's environment (E10.S2: INT-06, GIT-09, HOST-05).

* ``collector.py``: the worker reads each ready team's recent app logs (as the namespace's own
  ``deploy`` ServiceAccount) and, after a failed deploy, the end of its GitHub Actions log.
* ``redact.py``: bounded, cleaned and scrubbed of secrets before anything is stored.
* ``snapshots.py``: the latest reading per team, in Redis with an expiry.
* ``service.py``: the read side (deploy state from Postgres, logs from the reading).
* ``profile.py``: the team profile from the intake (INT-06), without names.
* ``gateway_mcp.py``: the MCP tools ``team_profile``, ``app_url``, ``deploy_status`` and
  ``app_logs`` on the hosted PathCreators MCP server (``/design/mcp``).
* ``jobs.py``: ``team_context.collect``. ``settings.py``: the bounds.

The team page reads ``GET /api/team-context/teams/{id}`` (``api/team_context.py``). See
``README.md``.
"""
