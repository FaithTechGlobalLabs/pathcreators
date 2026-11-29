"""Error reporting with Sentry, off unless the ``sentry_dsn`` secret file exists.

What is sent is kept small on purpose (NFR-11): no request bodies, cookies, auth headers,
user IPs or local variables. Events carry the environment, release and the process role
(``component``: api, gateway, worker), plus the request id (tagged by
``RequestContextMiddleware``) so an event can be matched to
its log lines.
"""

from __future__ import annotations

from typing import Any

import sentry_sdk
import structlog
from sentry_sdk.types import Event, Hint

from pathcreators import __version__
from pathcreators.observability.settings import ObservabilitySettings

log = structlog.get_logger(__name__)

# Headers that never leave the process, whatever the SDK's defaults become.
_DROP_HEADERS = frozenset(
    {"authorization", "cookie", "set-cookie", "x-api-key", "x-csrf-token", "proxy-authorization"}
)


def _scrub(event: Event, hint: Hint) -> Event | None:
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("cookies", None)
        request.pop("data", None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                k: v for k, v in headers.items() if k.lower() not in _DROP_HEADERS
            }
    return event


def init_sentry(settings: ObservabilitySettings, *, environment: str, component: str) -> bool:
    """Start the Sentry SDK if a DSN is configured. Returns whether it is on."""
    if settings.sentry_dsn is None or not settings.sentry_dsn.get_secret_value().strip():
        log.info("sentry.disabled", reason="no sentry_dsn secret")
        return False
    options: dict[str, Any] = {
        "dsn": settings.sentry_dsn.get_secret_value().strip(),
        "environment": environment,
        "release": settings.sentry_release or __version__,
        # sentry-sdk 3 "data collection": no user identity, cookies, bodies or frame locals;
        # sensitive-looking headers and query parameters are filtered by name.
        "data_collection": {
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_bodies": [],
            "url_query_params": {"mode": "denylist"},
            "stack_frame_variables": False,
        },
        "traces_sample_rate": settings.sentry_traces_sample_rate,
        "before_send": _scrub,
    }
    sentry_sdk.init(**options)
    sentry_sdk.set_tag("component", component)
    # Never log the DSN itself: it names the project and its key.
    log.info("sentry.enabled", environment=environment, component=component)
    return True
