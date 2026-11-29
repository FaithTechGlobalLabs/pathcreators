"""Team quotas and rate limits for the gateways (zone gateway-core, GW-02, GW-06, D-06).

``models.py`` the ``team_quotas`` table; ``provision.py`` creating a team's quota from its
event's defaults (outbox ``subscribers.py``, worker ``jobs.py``); ``store.py`` the live
counters, token buckets and leases (Redis, atomic Lua); ``service.py`` the access step and the
post-response reconcile; ``views.py`` what the API shows; ``cli.py`` the admin command.
"""
