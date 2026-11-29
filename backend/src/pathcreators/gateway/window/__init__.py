"""Event windows for the access pipeline (zone gateway-core, GW-02, GW-07, CLS-01).

* ``source.py``: ``DbEventWindows`` reads each event's AI window from the ``events`` table and
  caches it briefly; close early / extend (E06.S4) drop the cache over Redis.
* ``close.py``: the access cut-off once a window closes (E13.S1): the close is recorded and
  every builder token of the event revoked (run by the ``event_close.cut_off`` job).
* ``closed.py``: tokens a close revoked still answer "event closed" at the gateways (and
  "sign in again" once the window is extended); ``DbEventWindows`` answers for them.
* ``models.py``: ``access_closures`` and ``closed_builder_tokens``.
"""

from pathcreators.gateway.window.source import DbEventWindows

__all__ = ["DbEventWindows"]
