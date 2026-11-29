"""The E15.S2 pilot harness: synthetic personas drive the real product, collectors record the
success metrics M-1 … M-9 (``docs/requirements-v2.md`` §2.3).

* ``personas.py``: the simulated team and its observers (``docs/pilot/plan.md`` §2).
* ``timeline.py``: what only the client side can see (install timings, accounts a persona had
  to make, outbound calls, probes, incidents, observer notes), saved as JSON next to the run.
* ``metrics.py``: one collector per metric, reading the platform database (and the timeline).
  Stack-agnostic: the same collectors read the in-process smoke run, a ``just up`` stack or
  local staging.
* ``report.py``: writes ``docs/pilot/results/<run>.json`` and ``<run>.md``.
* ``collect.py``: ``python -m tests.pilot.collect`` runs the collectors against any database.
* ``journey.py``: the scripted persona journey in compressed time, in process (the smoke run).

Design: ``docs/pilot/harness.md``.
"""
