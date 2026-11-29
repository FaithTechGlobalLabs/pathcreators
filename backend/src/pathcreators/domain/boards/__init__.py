"""Team boards in Miro (E08.S1; BRN-01, BRN-02, D-03, A-6; ADR-007).

When a team is approved, ``subscribers.py`` gives it a Miro board copied from our template and
shared as "anyone with the link can edit" (or, if its event's ``miro_mode`` is
``frame_per_team``, a frame on the event's shared board). When it is withdrawn or rejected, link
access to the board is turned off. The team page shows the board to the team's members only
(``pathcreators/api/team_boards.py``, the ``miro-board`` team-page section).

- ``models``      ``team_boards`` and ``event_miro_boards``
- ``service``     ``ensure_board``, ``archive_board``, ``create_team_board`` (ADR-007's switch)
- ``subscribers`` ``team.approved`` -> ensure; ``team.withdrawn`` / ``team.rejected`` -> archive
- ``views``       what the team page is told
- ``cli``         ``python -m pathcreators.domain.boards status|sync``

Miro itself is behind ``pathcreators.integrations.miro``.
"""
