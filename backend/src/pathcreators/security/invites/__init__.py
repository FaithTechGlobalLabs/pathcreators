"""Invite links (X-8, ADR-006 amendment): an organiser hands someone a link; opening it lets
them set up an account with a password (``setup``) or choose a new password (``reset``).

* ``models.py``: ``invite_links`` (only a keyed hash of each token is stored).
* ``service.py``: make, list, revoke, preview and use links. Used by the API and by the admin
  command ``python -m pathcreators.domain.users invite``.
* ``router.py``: ``/api/invites`` for organisers, ``/api/auth/invite/{preview,accept}`` for the
  person with the link (mounted by ``pathcreators/api/invites.py``).
"""
