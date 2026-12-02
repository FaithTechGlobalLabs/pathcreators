"""The signed-in home dashboard's one read, ``GET /api/me/home`` (X-10).

Role-aware: a builder or team leader gets their current team, its next step and a status strip
(deploy, environment, AI budget with the limit that binds, the AI window); an event manager or
admin gets the events they manage with what needs them. The HTTP API is ``pathcreators/api/me.py``.
"""
