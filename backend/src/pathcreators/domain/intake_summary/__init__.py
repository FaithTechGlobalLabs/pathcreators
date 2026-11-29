"""Who is coming: the organisers' intake summary (INT-04) and the intake reminders (INT-05).

Reads the intake (``domain/intake``), never changes it. ``service.py`` builds the summary,
``reminders.py`` decides who gets which reminder and sends it, ``jobs.py`` runs it hourly on
the worker. The HTTP API is ``pathcreators/api/intake_summary.py``. See ``README.md``.
"""
