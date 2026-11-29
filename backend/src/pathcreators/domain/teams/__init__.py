"""Teams (zone domain-teams, REG-01 … REG-06): registering a team for an event, inviting
members by email or join link, the participant/builder flag, leadership transfer and
withdrawal, and the team roles that ``require_event_role`` sees (``roles.py``).

The HTTP API lives in ``pathcreators/api/teams/``. Rules and locks: ``service.py``. Tables
and their constraints: ``models.py``.
"""
