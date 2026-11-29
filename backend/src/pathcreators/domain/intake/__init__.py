"""Intake (zone domain-intake, INT-01 to INT-03): each member's answers about their skill
level, roles, device, GitHub username and support needs, and the team's project summary
written by the leader.

* ``models.py``: the ``intakes`` and ``team_projects`` tables.
* ``devices.py`` + ``devices.yaml``: the supported-device matrix (D-12, NFR-09). It is
  configuration: edit the YAML, or point ``PATHCREATORS_INTAKE_DEVICES_FILE`` at your own copy.
* ``service.py``: who may read and change what, and what counts as a complete intake.
* ``github.py``: checking a GitHub username with GitHub, and refreshing it by id after a
  rename (INT-02).

The HTTP API lives in ``pathcreators/api/intake/``.

**Privacy (NFR-11).** "Support needs" may be sensitive. Only the member, their team leader and
the event's managers (admins count as managers of every event) can read them. They are never
written to the audit log or to application logs.

**GitHub username (INT-02)**: required for builders, optional for participants. Only
``github_verified`` accounts may be invited: see ``README.md`` and ``github.py``.
"""
