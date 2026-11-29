"""Intake (zone domain-intake, INT-01, INT-03): each member's answers about their skill level,
roles, device and support needs, and the team's project summary written by the leader.

* ``models.py``: the ``intakes`` and ``team_projects`` tables.
* ``devices.py`` + ``devices.yaml``: the supported-device matrix (D-12, NFR-09). It is
  configuration: edit the YAML, or point ``PATHCREATORS_INTAKE_DEVICES_FILE`` at your own copy.
* ``service.py``: who may read and change what, and what counts as a complete intake.

The HTTP API lives in ``pathcreators/api/intake/``.

**Privacy (NFR-11).** "Support needs" may be sensitive. Only the member, their team leader and
the event's managers (admins count as managers of every event) can read them. They are never
written to the audit log or to application logs.

**GitHub username (INT-02)** is the next story, E05.S2. It adds its columns to ``intakes`` in
its own migration and one rule to ``service.missing_answers`` (required for builders).
"""
