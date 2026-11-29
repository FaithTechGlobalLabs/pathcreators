"""What Creator shows about a builder's team during a session (E06.S6, CRT-01 … CRT-03, CRT-06).

* ``service.session_status``: one cheap read for the banner, the pre-flight, the status line,
  the session hooks and ``/team-status``: team, event window, AI budget, last deploy, the
  builder's skill level (from the intake) and the FaithTech plugin version pinned for the
  event. Creator caches it on the device and asks at most once a minute.
* ``plugins``: the signed FaithTech plugin channel (``creator-plugin/package.sh`` builds it),
  served like the Creator release: only files listed in a signed ``SHA256SUMS``.

The routes are in ``pathcreators/api/creator_session.py``.
"""
