"""Gateway error responses in the Anthropic API's error shape, with the statuses E02.S1
measured against the real Claude Code CLI (ADR-002 error matrix):

* missing or invalid builder token: **401** ``authentication_error`` (GW-01);
* policy denials (window, approval, suspension, quota, spend cap, model not allowed): **429**
  ``rate_limit_error`` + ``x-should-retry: false``, shown at once, sent once;
* a team's rate limit or concurrency limit (E06.S3): **429** + ``retry-after``, with
  ``x-should-retry: true`` by default so Claude Code waits and retries by itself (a burst is
  smoothed); ``quota_rate_limit_client_retry=false`` shows the message at once instead;
* no upstream can serve (all tripped, rate-limited or probing; our connection pool full):
  **429** ``capacity_busy`` + ``x-should-retry: false`` + ``retry-after``, with "try again in
  N seconds". Not a retryable 529: Claude Code would retry it about ten times and multiply
  the load on upstreams that are already struggling;
* body too large: **413** ``request_too_large``; not JSON: **400** ``invalid_request_error``.

Every message is fixed text plus ids or names we chose. None ever quotes the request.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi.responses import JSONResponse

from pathcreators.gateway.access.pipeline import AccessDenied, DenialKind
from pathcreators.gateway.providers.sse import sse_event

ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    500: "api_error",
    529: "overloaded_error",
}

GATEWAY_MESSAGES = {
    "capacity_busy": "PathCreators: AI capacity is busy right now. Try again in {seconds} "
    "seconds. If this keeps happening, tell an organiser.",
    "too_large": "PathCreators: this request is too big for the gateway (over {limit} MiB). "
    "Try a smaller file or image, or start a new conversation with /clear.",
    "invalid_json": "PathCreators: the request body is not valid JSON.",
    "ambiguous_json": "PathCreators: the request body repeats a field (or uses NaN), so it "
    "could be read two ways. Send each field once.",
    "model_not_allowed": "PathCreators: the model {model} is not available at this event. "
    "Allowed: {allowed}. Pick one with /model.",
    "not_found": "PathCreators gateway: {path} is not served here.",
    "invalid_model": "PathCreators: that model name isn't valid. Pick a model with /model.",
    "too_large_for_models": "PathCreators: this conversation is too long for every AI model "
    "available at this event. Start a new conversation with /clear, or use /compact.",
    "internal": "PathCreators: something went wrong in the gateway. Try again; if it keeps "
    "happening, tell an organiser.",
    "stream_truncated": "PathCreators: the AI provider sent an incomplete response; retrying.",
    "stream_dropped": "PathCreators: the AI provider dropped the connection; retrying.",
    "gateway_restarting": "PathCreators: the gateway is restarting; retrying.",
}


@dataclass(frozen=True)
class GatewayError(Exception):
    status: int
    code: str
    message: str
    retry: bool = False
    retry_after: int | None = None

    @property
    def error_type(self) -> str:
        return ERROR_TYPES.get(self.status, "api_error")

    def body(self) -> dict[str, object]:
        return {
            "type": "error",
            "error": {
                "type": self.error_type,
                "message": self.message,
                "pathcreators_code": self.code,
            },
        }

    def response(self) -> JSONResponse:
        headers = {"x-should-retry": "true" if self.retry else "false"}
        if self.retry_after:
            headers["retry-after"] = str(self.retry_after)
        return JSONResponse(self.body(), status_code=self.status, headers=headers)

    @classmethod
    def from_denial(cls, denial: AccessDenied) -> GatewayError:
        status = 401 if denial.kind is DenialKind.AUTH else 429
        return cls(status, denial.code, denial.message, denial.retry, denial.retry_after)


def stream_error_event(message: str) -> bytes:
    """The Messages API's own mid-stream error event. Claude Code treats ``overloaded_error``
    as retryable, and its retry lands on a healthy upstream."""
    return sse_event(
        "error", {"type": "error", "error": {"type": "overloaded_error", "message": message}}
    )
