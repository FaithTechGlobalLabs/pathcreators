"""Email + password sign-in (X-8, ADR-006 amendment).

* ``policy.py``: what a password must be (NIST SP 800-63B: length and a small block list,
  no composition rules).
* ``hashing.py``: Argon2id, run off the event loop and bounded per process.
* ``models.py``: ``user_passwords``, one row per account that has a password.
* ``service.py``: set a password, check one at sign-in.
* ``router.py``: ``POST /api/auth/sign-in/password`` (mounted by ``pathcreators/api/invites.py``).

Passwords are set only through an invite link (``pathcreators.security.invites``): a setup
link for a new account, a reset link for an existing one. There is no email reset.
"""
