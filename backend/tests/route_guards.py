"""Every route has an auth guard, or is on an explicit allowlist (E14.S6 R-55).

``audit(app, allowlist)`` walks every route an app serves, including routers nested inside
other routers (``api/events/_access.py``, ``_window.py``), and reports:

* a route with no auth guard in its dependency tree that isn't on the allowlist;
* an unsafe method (POST/PUT/PATCH/DELETE) on a cookie route without the CSRF check;
* an allowlist entry that no longer matches a route, or whose route now has a guard
  (so the allowlist can't rot into a list of things nobody checks).

A guard is a dependency, anywhere in the tree, on ``require_user`` (``CurrentUser``,
``require_role``, ``require_event_role``; it also checks CSRF on unsafe methods) or on
``builder_session`` (a builder token as a bearer header, so no cookie and no CSRF).

The allowlist has three kinds of entry:

* ``PUBLIC``: anyone may call it with no credential at all;
* ``CSRF_FORM``: an anonymous form (sign-in, invite preview). It must depend on
  ``csrf_protect``, and the audit checks that it does;
* ``IN_HANDLER``: the handler checks the credential itself (a builder token read from the
  header, the GitHub HMAC, a GitHub OIDC token, or a local-only switch). Static analysis
  can't see that, so ``tests/db/test_route_guards_db.py`` (API) and
  ``tests/unit/test_route_guards.py`` (gateway) call each one without a credential and with
  a forged one, and expect a refusal.

An unsafe ``PUBLIC`` or ``IN_HANDLER`` route must say why it has no CSRF dependency.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from starlette.routing import Route

from pathcreators.api.creator_repository import builder_session
from pathcreators.security.auth.dependencies import csrf_protect, require_user

UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})


class Kind(Enum):
    PUBLIC = "public"
    CSRF_FORM = "anonymous form with CSRF"
    IN_HANDLER = "credential checked in the handler"


@dataclass(frozen=True)
class Exempt:
    kind: Kind
    reason: str
    no_csrf: str = ""
    """Why an unsafe PUBLIC / IN_HANDLER route has no CSRF dependency (required for those)."""


Key = tuple[str, str]  # (method, path)
Allowlist = Mapping[Key, Exempt]

_BUILDER = "builder token (bearer header), checked by the handler"
_BEARER_NO_COOKIE = "bearer credential, not a cookie: a browser can't forge it cross-site"


def _bearer(reason: str = _BUILDER) -> Exempt:
    return Exempt(Kind.IN_HANDLER, reason, no_csrf=_BEARER_NO_COOKIE)


API_ALLOWLIST: dict[Key, Exempt] = {
    # --- probes and the status page ---------------------------------------------------------
    ("GET", "/healthz"): Exempt(Kind.PUBLIC, "liveness probe"),
    ("GET", "/readyz"): Exempt(Kind.PUBLIC, "readiness probe"),
    ("GET", "/api/health"): Exempt(Kind.PUBLIC, "status page; trimming it is R-40 (after pilot)"),
    # --- OpenAPI (R-40: turned off outside dev after the pilot) ----------------------------
    ("GET", "/openapi.json"): Exempt(Kind.PUBLIC, "API schema, R-40"),
    ("GET", "/docs"): Exempt(Kind.PUBLIC, "API docs page, R-40"),
    ("GET", "/docs/oauth2-redirect"): Exempt(Kind.PUBLIC, "API docs page, R-40"),
    ("GET", "/redoc"): Exempt(Kind.PUBLIC, "API docs page, R-40"),
    # --- web sign-in -----------------------------------------------------------------------
    ("GET", "/api/auth/session"): Exempt(
        Kind.PUBLIC, "says whether you're signed in and hands out the CSRF token"
    ),
    ("POST", "/api/auth/sign-in"): Exempt(Kind.CSRF_FORM, "sign-in form (email)"),
    ("POST", "/api/auth/sign-in/code"): Exempt(Kind.CSRF_FORM, "sign-in form (one-time code)"),
    ("POST", "/api/auth/sign-in/link/preview"): Exempt(Kind.CSRF_FORM, "magic-link preview"),
    ("POST", "/api/auth/sign-in/link"): Exempt(Kind.CSRF_FORM, "magic-link completion"),
    ("POST", "/api/auth/sign-out"): Exempt(Kind.CSRF_FORM, "signing out works without a session"),
    ("POST", "/api/auth/sign-in/password"): Exempt(Kind.CSRF_FORM, "sign-in form (password)"),
    ("POST", "/api/auth/invite/preview"): Exempt(
        Kind.CSRF_FORM, "an invite link says what it's for before it's used"
    ),
    ("POST", "/api/auth/invite/accept"): Exempt(
        Kind.CSRF_FORM, "set up an account (or a new password) from an invite link"
    ),
    ("POST", "/api/teams/invites/preview"): Exempt(
        Kind.CSRF_FORM, "an invite link shows its team before you sign in"
    ),
    ("POST", "/api/auth/dev-login"): Exempt(
        Kind.IN_HANDLER,
        "404 unless dev login is on and the environment is local (start-up refuses otherwise)",
        no_csrf="the handler checks csrf_ok itself, after the local-only switch",
    ),
    # --- Creator sign-in (RFC 8628 device flow) ---------------------------------------------
    ("POST", "/api/creator/device/code"): Exempt(
        Kind.PUBLIC,
        "device flow: starts a sign-in, rate limited per IP",
        no_csrf="form post from the CLI; it grants nothing until a signed-in person approves",
    ),
    ("POST", "/api/creator/device/token"): Exempt(
        Kind.PUBLIC,
        "device flow: polls with the secret device code, rate limited per IP",
        no_csrf="the device code is the credential, sent in the body, not a cookie",
    ),
    # --- Creator: builder token checked by the handler --------------------------------------
    ("GET", "/api/creator/me"): _bearer(),
    ("POST", "/api/creator/logout"): _bearer(),
    ("GET", "/api/creator/session"): _bearer(),
    ("GET", "/api/ai-usage/me"): _bearer(),
    ("POST", "/api/help/creator"): _bearer(),
    # --- Creator install and update files (signed; public by design) -----------------------
    ("GET", "/api/creator/release"): Exempt(Kind.PUBLIC, "Creator release manifest (signed)"),
    ("GET", "/api/creator/install.sh"): Exempt(Kind.PUBLIC, "installer script"),
    ("GET", "/api/creator/install.ps1"): Exempt(Kind.PUBLIC, "installer script"),
    ("GET", "/api/creator/signing-key.pem"): Exempt(Kind.PUBLIC, "release public key"),
    ("GET", "/api/creator/download/{name}"): Exempt(
        Kind.PUBLIC, "release files; names must be in the signed manifest"
    ),
    ("GET", "/api/creator/plugin"): Exempt(Kind.PUBLIC, "plugin release manifest"),
    ("GET", "/api/creator/plugin/download/{name}"): Exempt(
        Kind.PUBLIC, "plugin bundles and signed checksums"
    ),
    ("GET", "/api/gateway/client-config"): Exempt(
        Kind.PUBLIC, "the AI gateway's public address, for `creator setup`"
    ),
    # --- machine-to-machine ----------------------------------------------------------------
    ("POST", "/api/github/webhook"): Exempt(
        Kind.IN_HANDLER,
        "GitHub webhook: HMAC signature over the body",
        no_csrf="HMAC-signed by GitHub; no cookie is read",
    ),
    ("POST", "/api/deployments/report"): _bearer(
        "deploy report: the run's GitHub Actions OIDC token, verified by the handler"
    ),
    # --- browser observability --------------------------------------------------------------
    ("GET", "/api/observability/client-config"): Exempt(
        Kind.PUBLIC, "the browser's Sentry DSN and sample rates"
    ),
    ("POST", "/api/observability/sentry-tunnel"): Exempt(
        Kind.PUBLIC,
        "browser Sentry envelopes to our project only; rate limited per IP and globally",
        no_csrf="acts as no one and reads no cookie; 404 without a DSN",
    ),
    ("POST", "/api/observability/debug/error"): Exempt(
        Kind.IN_HANDLER,
        "404 unless observability_debug_endpoints (local staging only); raises on purpose",
        no_csrf="changes nothing; it only raises",
    ),
}

GATEWAY_ALLOWLIST: dict[Key, Exempt] = {
    ("GET", "/healthz"): Exempt(Kind.PUBLIC, "liveness probe"),
    ("GET", "/readyz"): Exempt(Kind.PUBLIC, "readiness probe"),
    ("POST", "/v1/messages"): _bearer("builder token, checked by the access pipeline"),
    ("POST", "/v1/messages/count_tokens"): _bearer("builder token, checked by the access pipeline"),
    ("GET", "/design/mcp"): _bearer("builder token, checked by the design gateway's pipeline"),
    ("POST", "/design/mcp"): _bearer("builder token, checked by the design gateway's pipeline"),
    ("DELETE", "/design/mcp"): _bearer("builder token, checked by the design gateway's pipeline"),
    ("GET", "/design/status"): _bearer("builder token, checked by the design gateway"),
    **{
        (method, "/{rest:path}"): Exempt(
            Kind.PUBLIC,
            "catch-all: answers 404 for every path the gateway doesn't serve",
            no_csrf="does nothing but answer 404",
        )
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE")
    },
}


@dataclass(frozen=True)
class Served:
    method: str
    path: str
    guards: frozenset[str]
    """``session`` (require_user), ``builder`` (builder_session), ``csrf`` (csrf_protect)."""


def _calls(dependant: Dependant | None) -> Iterator[Any]:
    for sub in dependant.dependencies if dependant is not None else ():
        yield sub.call
        yield from _calls(sub)


def _guards(dependant: Dependant | None) -> frozenset[str]:
    found: set[str] = set()
    for call in _calls(dependant):
        if call is require_user:
            found.update({"session", "csrf"})  # require_user checks CSRF on unsafe methods
        elif call is builder_session:
            found.add("builder")
        elif call is csrf_protect:
            found.add("csrf")
    return frozenset(found)


def _flatten(routes: list[Any]) -> Iterator[Any]:
    for route in routes:
        contexts = getattr(route, "effective_route_contexts", None)
        if contexts is not None:  # an included router (FastAPI >= 0.165), nested included
            yield from contexts()
        else:
            yield route


def served_routes(app: FastAPI) -> list[Served]:
    """Every (method, path) the app answers, with the guards in its dependency tree."""
    served: list[Served] = []
    for route in _flatten(list(app.routes)):
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if not methods or not isinstance(path, str):
            # A mount or websocket would slip past this audit: refuse to guess.
            kind = type(getattr(route, "original_route", route)).__name__
            raise AssertionError(f"route_guards can't audit a {kind} at {path!r}; extend it")
        if getattr(route, "dependant", None) is None and not isinstance(route, Route):
            raise AssertionError(f"route_guards can't read the dependencies of {path!r}")
        guards = _guards(getattr(route, "dependant", None))
        served.extend(
            Served(method, path, guards) for method in sorted(set(methods) - IGNORED_METHODS)
        )
    return served


def audit(app: FastAPI, allowlist: Allowlist) -> list[str]:
    """Problems found, one line each; empty when every route is accounted for."""
    problems: list[str] = []
    served = served_routes(app)
    seen: set[Key] = set()
    for route in served:
        key = (route.method, route.path)
        seen.add(key)
        name = f"{route.method} {route.path}"
        authenticated = bool(route.guards & {"session", "builder"})
        entry = allowlist.get(key)
        if authenticated:
            # A session guard (require_user) checks CSRF itself; a builder token is a header.
            if entry is not None:
                problems.append(f"stale allowlist entry, the route has a guard now: {name}")
            continue
        if entry is None:
            problems.append(
                f"no auth guard: {name} (use CurrentUser / require_role / require_event_role /"
                " builder_session, or add it to the allowlist with a reason)"
            )
            continue
        if not entry.reason:
            problems.append(f"allowlist entry without a reason: {name}")
        if entry.kind is Kind.CSRF_FORM and "csrf" not in route.guards:
            problems.append(f"anonymous form without csrf_protect: {name}")
        if (
            entry.kind is not Kind.CSRF_FORM
            and route.method in UNSAFE
            and "csrf" not in route.guards
            and not entry.no_csrf
        ):
            problems.append(f"unsafe method without CSRF, and no reason given: {name}")
    for key in sorted(set(allowlist) - seen):
        problems.append(f"stale allowlist entry, no such route: {key[0]} {key[1]}")
    return problems
