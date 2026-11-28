"""CSRF protection for state-changing requests.

Every POST/PUT/PATCH/DELETE must send ``X-CSRF-Token``. The web app gets the token from
``GET /api/auth/session`` (and from every sign-in response):

* **Signed in:** the token is an HMAC of the session token (keyed with ``session_secret``),
  so it is bound to the session and changes when the session rotates.
* **Not signed in** (the sign-in forms): a random token in a cookie, sent back in the header
  (double submit). The cookie is ``__Host-`` prefixed outside local dev, so no subdomain can
  plant one.

A request the browser marks ``Sec-Fetch-Site: cross-site`` is refused outright. Together
with ``SameSite=Lax`` cookies this stops another site from acting as the signed-in person.

``require_user`` (and every guard built on it) checks CSRF for unsafe methods, so routes
that use a guard are covered. A public state-changing route adds ``Depends(csrf_protect)``.
"""

from __future__ import annotations

import hmac
import secrets

from fastapi import Request

from pathcreators.security.auth.config import AuthConfig
from pathcreators.security.auth.tokens import keyed_hash

CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def session_csrf_token(config: AuthConfig, session_token: str) -> str:
    return keyed_hash(config.session_key, "csrf", session_token).hex()


def new_anonymous_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_ok(request: Request, config: AuthConfig) -> bool:
    if request.method in SAFE_METHODS:
        return True
    if request.headers.get("sec-fetch-site") == "cross-site":
        return False
    sent = request.headers.get(CSRF_HEADER)
    if not sent:
        return False
    session_token = request.cookies.get(config.session_cookie)
    if session_token:
        expected = session_csrf_token(config, session_token)
    else:
        expected = request.cookies.get(config.csrf_cookie) or ""
    return bool(expected) and hmac.compare_digest(sent.encode(), expected.encode())
