"""The event close (E13.S1, CLS-01, CLS-03, CLS-04): access ends when the event ends.

* ``jobs.py``: ``event_close.cut_off`` (every minute) applies each event's access cut-off once
  its AI window has been closed for longer than the builder-token grace period: the close is
  recorded and every builder token revoked (``gateway/window/close.py``, zone gateway-core);
  ``event_close.reminders`` sends the close reminders.
* ``reminders.py`` + ``email_templates/``: T-24 h and T-1 h reminders to every member of
  every approved team, on how to keep their work. ``models.py`` is their never-twice log.
* ``settings.py``: schedules. The close policy's periods, which the reminders describe once
  E13.S2 turns it on, are in the shared ``pathcreators.close_policy``.
* ``window_view.py`` (API ``/api/event-close``): the AI access times the team page shows.
* ``personal_data.py``: the reminder log in the member's export, and its retention.

The gateways themselves refuse after the close from the event's window alone, and answer
"event closed" for the revoked tokens (``gateway/window/closed.py``). Repos, apps and
databases follow the close policy (D-10, E13.S2), starting from ``event.access_closed``.
"""
