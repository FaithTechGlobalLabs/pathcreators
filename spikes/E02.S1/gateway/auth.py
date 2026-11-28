"""Builder-token auth and access checks (GW-01, GW-02, GW-07, GW-08).

The spike keeps event/team/builder state in a JSON file that is re-read when
it changes, so the demo can close an event or exhaust a quota live. The real
service keeps this in Postgres with a Redis cache (implementation-plan §3).

Builder tokens are never stored: only HMAC-SHA256(pepper, token). The pepper
is a secret file (`builder_token_pepper`).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Request

# Messages are what the builder sees inside Claude Code ("API Error: <status> <message>").
# Plain language, one clear next step (GW-02, CRT-02 tone).
MESSAGES = {
    "no_token": "PathCreators: this device is not signed in (no builder token). Run `creator login`, then try again.",
    "bad_token": "PathCreators: your builder token is not valid or has expired. Run `creator login` to sign in again.",
    "builder_suspended": "PathCreators: your AI access is paused by the event team. Please talk to an organiser at the help desk.",
    "team_not_approved": "PathCreators: your team is not approved for this event yet, so AI access is off. Your team leader can check the team page.",
    "team_suspended": "PathCreators: your team's AI access is paused by the event team. Please talk to an organiser at the help desk.",
    "window_not_open": "PathCreators: the build window for {event} has not opened yet. It opens at {start} UTC.",
    "event_closed": "PathCreators: event closed. The build window for {event} has ended, so AI access is off. Your code is safe in your team repo.",
    "quota_exhausted": "PathCreators: your team has used 100% of its AI budget for {event}. Ask an organiser at the help desk if you need more.",
    "no_upstream": "PathCreators: AI capacity is busy right now. Claude Code will retry automatically; if this keeps happening, tell an organiser.",
}


# Policy denials use 429 + `x-should-retry: false`. Measured with Claude Code 2.1.332
# (evidence/t2-error-matrix.jsonl): with an apiKeyHelper, 401/403 are retried ~13 times over
# ~4 minutes (helper re-run each time) and shown as "Failed to authenticate"; 400 triggers
# ~5 capability-stripping retries; 429 + x-should-retry:false is shown at once, once.
POLICY_STATUS = 429

ERROR_TYPE = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error", 429: "rate_limit_error", 529: "overloaded_error"}


@dataclass
class GatewayDenied(Exception):
    status: int
    error_type: str
    code: str
    message: str
    retry: bool = False

    def body(self) -> dict[str, Any]:
        return {"type": "error", "error": {"type": self.error_type, "message": self.message, "pathcreators_code": self.code}}

    def headers(self) -> dict[str, str]:
        # Tell Claude Code not to retry policy denials: it otherwise re-runs the
        # apiKeyHelper and retries 401/403 up to 10 times (code.claude.com errors doc).
        return {"x-should-retry": "true" if self.retry else "false"}


@dataclass
class Principal:
    builder_id: str
    team_id: str
    event_id: str


def hash_token(pepper: str, token: str) -> str:
    return hmac.new(pepper.encode(), token.encode(), hashlib.sha256).hexdigest()


def extract_token(request: Request) -> str | None:
    """Claude Code sends an apiKeyHelper value as both x-api-key and Authorization: Bearer."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return request.headers.get("x-api-key") or None


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class BuilderRegistry:
    def __init__(self, state_file: Path, pepper: str, denial_status: dict[str, int] | None = None) -> None:
        self.state_file = state_file
        self.pepper = pepper
        self.denial_status = dict(denial_status or {})
        self._mtime = -1.0
        self._state: dict[str, Any] = {}
        self.used_tokens: dict[str, int] = {}  # team_id -> tokens used in this process

    def _load(self) -> dict[str, Any]:
        mtime = self.state_file.stat().st_mtime
        if mtime != self._mtime:
            self._state = json.loads(self.state_file.read_text())
            self._mtime = mtime
        return self._state

    def team_used(self, team_id: str) -> int:
        team = self._load()["teams"][team_id]
        return int(team.get("used_tokens_baseline", 0)) + self.used_tokens.get(team_id, 0)

    def record_usage(self, team_id: str, tokens: int) -> None:
        self.used_tokens[team_id] = self.used_tokens.get(team_id, 0) + tokens

    def authorize(self, token: str | None, now: datetime | None = None) -> Principal:
        try:
            return self._authorize(token, now)
        except GatewayDenied as e:
            status = self.denial_status.get(e.code)
            if status and status != e.status:
                e.status, e.error_type = status, ERROR_TYPE.get(status, e.error_type)
            raise

    def _authorize(self, token: str | None, now: datetime | None = None) -> Principal:
        now = now or datetime.now(UTC)
        if not token:
            raise GatewayDenied(401, "authentication_error", "no_token", MESSAGES["no_token"])
        state = self._load()
        digest = hash_token(self.pepper, token)
        builder = next((b for b in state["builders"] if hmac.compare_digest(b["token_hmac"], digest)), None)
        if builder is None:
            raise GatewayDenied(401, "authentication_error", "bad_token", MESSAGES["bad_token"])
        team = state["teams"][builder["team"]]
        event_id = team["event"]
        event = state["events"][event_id]
        ev_name = event.get("name", event_id)
        if not builder.get("active", True):
            raise GatewayDenied(POLICY_STATUS, "rate_limit_error", "builder_suspended", MESSAGES["builder_suspended"])
        if not team.get("approved", False):
            raise GatewayDenied(POLICY_STATUS, "rate_limit_error", "team_not_approved", MESSAGES["team_not_approved"])
        if team.get("suspended", False):
            raise GatewayDenied(POLICY_STATUS, "rate_limit_error", "team_suspended", MESSAGES["team_suspended"])
        start, end = _parse_ts(event["window_start"]), _parse_ts(event["window_end"])
        if now < start:
            raise GatewayDenied(POLICY_STATUS, "rate_limit_error", "window_not_open", MESSAGES["window_not_open"].format(event=ev_name, start=start.strftime("%Y-%m-%d %H:%M")))
        if event.get("closed") or now >= end:
            raise GatewayDenied(POLICY_STATUS, "rate_limit_error", "event_closed", MESSAGES["event_closed"].format(event=ev_name))
        if self.team_used(builder["team"]) >= int(team["quota_tokens"]):
            raise GatewayDenied(POLICY_STATUS, "rate_limit_error", "quota_exhausted", MESSAGES["quota_exhausted"].format(event=ev_name))
        return Principal(builder_id=builder["id"], team_id=builder["team"], event_id=event_id)
