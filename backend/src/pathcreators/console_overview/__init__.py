"""The event manager console's overview: every team's readiness and usage at a glance (E12.S1,
OPS-01).

* ``service.py`` reads one event's teams with a fixed number of statements, however many teams
  there are (no N+1): the members with their intakes, then one aggregate statement for
  everything else (environment and parts, repository and invitations, Creator sign-ins, AI
  quota, deploys, help requests, database size).
* ``attention.py`` holds the documented "needs attention" rules.
* ``demo.py`` seeds a realistic 50-team event (the performance test and the live demo).

The HTTP API is ``pathcreators/api/console_overview.py``.
"""
