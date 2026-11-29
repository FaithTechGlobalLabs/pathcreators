"""Builder tokens and the Creator device flow (zone be-device-auth, E06.S1; INS-02, GW-01).

* ``models.py``: ``builder_tokens`` (hashed + peppered, scoped to builder + team + event,
  expiring, revocable) and ``device_authorizations`` (RFC 8628 requests).
* ``service.py``: start, approve/deny, exchange, issue and revoke.
* ``lookup.py``: token → builder + team + event for the gateways (``builder_token_verifier``).
* ``subscribers.py``: revoke tokens when a team or a builder loses access (outbox).
* ``router.py``: ``/api/creator`` (device flow, ``me``, ``logout``, downloads).
* ``downloads.py``: the Creator release folder and the install scripts.

Design notes and the operator view: ``README.md`` in this folder.
"""
