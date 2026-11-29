"""The console's per-team actions and audit log viewer (E12.S2, OPS-02, OPS-03, NFR-12).

Most console actions call the API that already owns them (approve, provision, suspend, close
early...). This package holds only the few a manager couldn't do before, each calling the
existing services so every rule and every audit entry stays in one place (creating the
repository on the team's behalf is ``team_repos.service.request_creation(on_behalf=...)``):

* ``quota.py``: see and change a team's AI quota (what ``python -m pathcreators.gateway.quota
  set`` does, for a signed-in manager, audited as that manager).
* ``audit_view.py``: the audit log for the console, scoped to the events the person manages,
  filtered by event, team, actor, action and time, with names for display.

The routes are ``pathcreators/api/console_actions.py``.
"""
