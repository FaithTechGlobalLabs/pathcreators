"""No prompt or response content leaves the gateway in logs, metrics or error reports (GW-10,
NFR-11). Content logging is not a feature: there is no switch to turn it on.

How that is kept true:

* The proxy never passes a request or response body, or anything parsed from one other than
  the model name and token counts, to a logger, a metric label or an exception message.
  Error messages are fixed text (``errors.py``).
* Error reports: ``install_sentry_scrubber`` adds a Sentry event processor (on top of the
  platform's ``before_send``, E14.S3) that drops request bodies, query strings, cookies and
  credential headers, breadcrumb payloads, extra data and frame locals from every event.
* ``tests/gateway/test_no_content_logging.py`` sends a sentinel string in prompts, tool
  results and streamed answers through every path (success, stream, truncated stream,
  dropped upstream, malformed JSON, upstream errors, an internal crash) and checks it never
  appears in the log output, the metrics exposition or a captured Sentry event.

What *is* recorded (GW-10 metadata): who (builder, team and event ids), when, sizes, model,
upstream, status, outcome and token counts.
"""

from __future__ import annotations

from typing import Any

import sentry_sdk

_DROP_HEADERS = frozenset(
    {"authorization", "x-api-key", "cookie", "set-cookie", "proxy-authorization"}
)
_installed = False


def scrub_event(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Remove everything from a Sentry event that could carry content or credentials."""
    request = event.get("request")
    if isinstance(request, dict):
        for key in ("data", "cookies", "query_string", "env"):
            request.pop(key, None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                k: v for k, v in headers.items() if k.lower() not in _DROP_HEADERS
            }
    event.pop("extra", None)
    breadcrumbs = event.get("breadcrumbs")
    values = breadcrumbs.get("values") if isinstance(breadcrumbs, dict) else breadcrumbs
    if isinstance(values, list):
        for crumb in values:
            if isinstance(crumb, dict):
                crumb.pop("data", None)
    for exc in (event.get("exception") or {}).get("values") or []:
        for frame in (exc.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    for thread in (event.get("threads") or {}).get("values") or []:
        for frame in (thread.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    return event


def install_sentry_scrubber() -> None:
    """Add ``scrub_event`` to every Sentry event this process sends. Safe to call twice."""
    global _installed
    if _installed:
        return
    sentry_sdk.get_global_scope().add_event_processor(scrub_event)  # type: ignore[arg-type]
    _installed = True
