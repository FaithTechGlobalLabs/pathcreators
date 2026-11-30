"""Error reporting with Sentry, off unless the ``sentry_dsn`` secret file exists.

What is sent is kept small on purpose (NFR-11): no request bodies, cookies, auth headers,
user IPs or local variables. Events carry the environment, release and the process role
(``component``: api, gateway, worker), plus the request id (tagged by
``RequestContextMiddleware``) so an event can be matched to
its log lines.

Errors that the code catches and logs (``log.exception`` / ``log.error``: the job runner, the
outbox dispatcher, close steps, the webhook receiver) are sent too, through the logging
integration at ``ERROR`` (E14.S6 R-37). sentry-sdk 3 no longer does this by default, so
without it the worker would send nothing at all.

Breadcrumbs are scrubbed before they leave (R-38): an outgoing request's breadcrumb keeps only
the scheme and host, because some URLs are themselves secrets (a Slack or Discord chat webhook
puts its key in the path), and every breadcrumb, log message and exception text is passed
through the same secret patterns.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlsplit

import sentry_sdk
import structlog
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.types import Breadcrumb, BreadcrumbHint, Event, Hint

from pathcreators import __version__
from pathcreators.observability.settings import ObservabilitySettings

log = structlog.get_logger(__name__)

# Headers that never leave the process, whatever the SDK's defaults become.
_DROP_HEADERS = frozenset(
    {"authorization", "cookie", "set-cookie", "x-api-key", "x-csrf-token", "proxy-authorization"}
)


REDACTED = "[redacted]"

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bpcb_[A-Za-z0-9_\-]{8,}"),  # builder tokens
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}"),  # Anthropic keys
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),  # GitHub tokens (ghs_ is an App's)
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),  # GitHub fine-grained tokens
    re.compile(r"\bdop_v1_[A-Za-z0-9]{20,}"),  # DigitalOcean API tokens
    re.compile(r"(?i)hooks\.slack\.com/services/[^\s\"'<>]+"),
    re.compile(r"(?i)discord(?:app)?\.com/api/webhooks/[^\s\"'<>]+"),
    re.compile(r"(?i)(?<=://)[^/\s:@]+:[^/\s@]+@"),  # user:password@ in a URL
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
)


def scrub_text(text: str) -> str:
    """``text`` with anything secret-shaped replaced by ``[redacted]``."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {k: _scrub_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub_value(v) for v in value]
    return value


_HTTP_CLIENT_LOGGERS = frozenset({"httpx", "httpx2", "httpcore", "urllib3"})
"""HTTP client libraries that log each request's full URL ("HTTP Request: GET https://…")."""
_URL_PATH = re.compile(r"(https?://[^/\s\"']+)/[^\s\"']*")


def _origin(url: str) -> str:
    """Scheme and host only: the path and query of an outgoing URL may be a credential."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return REDACTED
    if not parts.scheme or not parts.hostname:
        return REDACTED
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}/{REDACTED}"


def _scrub_breadcrumb(crumb: Breadcrumb, hint: BreadcrumbHint) -> Breadcrumb | None:
    data = crumb.get("data")
    if isinstance(data, dict):
        if crumb.get("category") == "httplib" or crumb.get("type") == "http":
            if isinstance(data.get("url"), str):
                data["url"] = _origin(data["url"])
            for key in ("http.query", "http.fragment"):
                if data.get(key):
                    data[key] = REDACTED
        crumb["data"] = _scrub_value(data)
    if isinstance(crumb.get("message"), str):
        message = scrub_text(crumb["message"])
        if crumb.get("category") in _HTTP_CLIENT_LOGGERS:
            message = _URL_PATH.sub(rf"\1/{REDACTED}", message)
        crumb["message"] = message
    return crumb


_STRUCTLOG_META = frozenset({"event", "level", "logger", "timestamp", "exc_info", "stack_info"})


def _from_structlog(event: Event, hint: Hint) -> None:
    """A structlog call reaches the logging integration as a dict, and Sentry would use its
    ``repr`` (timestamp included) as the message, so no two events would ever group. Use the
    event name as the message and keep the other fields as ``extra``."""
    record = (hint or {}).get("log_record")
    fields = getattr(record, "msg", None)
    if not isinstance(fields, dict) or not isinstance(fields.get("event"), str):
        return
    event["logentry"] = {"message": fields["event"], "params": []}
    extra = {k: v for k, v in fields.items() if k not in _STRUCTLOG_META}
    if extra:
        event.setdefault("extra", {})["log"] = {
            k: v if isinstance(v, str) else repr(v) for k, v in extra.items()
        }


def _scrub(event: Event, hint: Hint) -> Event | None:
    _from_structlog(event, hint)
    if isinstance(event.get("extra"), dict):
        event["extra"] = _scrub_value(event["extra"])
    for value in (event.get("exception") or {}).get("values") or []:
        if isinstance(value, dict) and isinstance(value.get("value"), str):
            value["value"] = scrub_text(value["value"])
    entry = event.get("logentry")
    if isinstance(entry, dict):
        for key in ("message", "formatted"):
            if isinstance(entry.get(key), str):
                entry[key] = scrub_text(entry[key])
        if entry.get("params"):
            entry["params"] = _scrub_value(entry["params"])
    if isinstance(event.get("message"), str):
        event["message"] = scrub_text(event["message"])
    crumbs = event.get("breadcrumbs")
    values = crumbs.get("values") if isinstance(crumbs, dict) else None
    for crumb in values or []:
        if isinstance(crumb, dict):
            _scrub_breadcrumb(crumb, {})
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
        "before_breadcrumb": _scrub_breadcrumb,
        # Caught-and-logged errors become events (R-37); info and up stay as breadcrumbs.
        "integrations": [
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
    }
    sentry_sdk.init(**options)
    sentry_sdk.set_tag("component", component)
    # Never log the DSN itself: it names the project and its key.
    log.info("sentry.enabled", environment=environment, component=component)
    return True
