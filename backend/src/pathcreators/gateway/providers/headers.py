"""Which headers cross the gateway (proven in E02.S1, ADR-002).

* **To the upstream:** every ``anthropic-*`` header verbatim (betas are never allowlisted:
  Anthropic's gateway guidance asks for pass-through), every ``x-claude-code-*`` header
  (session id, request class), and ``content-type``. The builder's credentials
  (``authorization``, ``x-api-key``), cookies and hop-by-hop headers are never copied; the
  adapter adds the pool's own key. ``Accept-Encoding: identity`` asks for an uncompressed
  body, because the gateway streams bytes straight through and drops ``content-encoding``.
* **Back to the builder:** only ``content-type``, ``request-id``, ``retry-after`` and
  ``x-should-retry``.
"""

from __future__ import annotations

from collections.abc import Mapping

FORWARD_PREFIXES = ("anthropic-", "x-claude-code-")
FORWARD_EXACT = frozenset({"content-type"})
RESPONSE_HEADERS = frozenset({"content-type", "request-id", "retry-after", "x-should-retry"})
NO_COMPRESSION = {"accept-encoding": "identity"}
DEFAULT_ANTHROPIC_VERSION = "2023-06-01"


def forward_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {
        k.lower(): v
        for k, v in headers.items()
        if k.lower().startswith(FORWARD_PREFIXES) or k.lower() in FORWARD_EXACT
    }


def forward_response_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k.lower(): v for k, v in headers.items() if k.lower() in RESPONSE_HEADERS}
