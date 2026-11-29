"""Event windows for the access pipeline (zone gateway-core, GW-02, GW-07).

``DbEventWindows`` reads each event's AI window from the ``events`` table and caches it
briefly. E06.S4 adds close-early / extend and event-driven cache invalidation.
"""

from pathcreators.gateway.window.source import DbEventWindows

__all__ = ["DbEventWindows"]
