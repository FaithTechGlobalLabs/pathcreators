"""What an alert says, in plain words (NFR-08, docs/brand/voice-and-copy.md): one headline,
one sentence of detail, one next step. The same words go into the email, the chat message and
the console, so a manager recognises an alert wherever they see it first.

Names (team, event, builder) are read at send time; ``details`` hold only ids and numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pathcreators.alerts.models import AlertKind

LIMIT_WORDS = {
    "budget": "its AI budget",
    "spend_cap": "the event's spend cap",
    "tokens": "its AI tokens",
    "requests": "its AI requests",
}
UPSTREAM_LIMIT_WORDS = {
    "requests_per_minute": "requests per minute",
    "tokens_per_minute": "tokens per minute",
}
PART_WORDS = {
    "namespace": "hosting space",
    "database": "database",
    "repository": "GitHub repository",
    "web_address": "web address",
}


@dataclass(frozen=True)
class AlertNames:
    event: str
    team: str | None = None
    builder: str | None = None


@dataclass(frozen=True)
class AlertText:
    headline: str
    detail: str
    next_step: str


def _service(details: dict[str, Any]) -> str:
    return "design" if details.get("service") == "design" else "AI"


def _limit(details: dict[str, Any]) -> str:
    if details.get("service") == "design":
        return "its design requests"
    return LIMIT_WORDS.get(str(details.get("limiting")), "its AI budget")


def describe(kind: str, subject: str, details: dict[str, Any], names: AlertNames) -> AlertText:
    team = names.team or "A team"
    builder = names.builder or "a builder"
    match AlertKind(kind):
        case AlertKind.PROVISIONING_FAILED:
            parts = [PART_WORDS.get(p, p) for p in details.get("parts") or []]
            what = f" ({', '.join(parts)})" if parts else ""
            return AlertText(
                f"{team}: setting up the team's tools failed",
                f"Part of {team}'s setup{what} stopped after its automatic retries.",
                "Open the console to see the error and try again from there.",
            )
        case AlertKind.REPO_FAILED:
            return AlertText(
                f"{team}: there's a problem with the team's GitHub repository",
                "Adding or removing people on the repository failed, or it was left under "
                "another name.",
                "Open the console to see what happened and fix it before the team gets stuck.",
            )
        case AlertKind.QUOTA_80:
            percent = details.get("percent", 80)
            return AlertText(
                f"{team} has used {percent}% of {_limit(details)}",
                f"When it runs out, {_service(details)} pauses for the whole team.",
                "Check in with the team, or raise its quota if it needs more.",
            )
        case AlertKind.QUOTA_100:
            return AlertText(
                f"{team} has used all of {_limit(details)}",
                f"{_service(details)} is paused for the whole team until someone raises the quota.",
                "Talk to the team, and raise its quota if it should carry on.",
            )
        case AlertKind.UPSTREAM_NEAR_LIMIT:
            limit = UPSTREAM_LIMIT_WORDS.get(str(details.get("limit")), "its limit")
            return AlertText(
                f"AI capacity is close to its limit ({subject})",
                f"The {subject} connection is at {details.get('percent', 80)}% of its {limit}.",
                "Builders may soon see slow or refused requests. Add capacity or ask teams to "
                "slow down.",
            )
        case AlertKind.UPSTREAM_UNHEALTHY:
            return AlertText(
                f"An AI provider connection is failing ({subject})",
                f"The {subject} connection failed {details.get('failures', 0)} times in a row. "
                "The gateway sends requests elsewhere where it can.",
                "Builders may see slower or failed requests. Tell the platform team if it "
                "doesn't recover in a few minutes.",
            )
        case AlertKind.GATEWAY_ERRORS:
            return AlertText(
                f"AI requests are failing for {names.event}",
                f"{details.get('errors', 0)} of {details.get('requests', 0)} AI requests failed "
                f"in the last {details.get('window_minutes', 5)} minutes.",
                "Builders are probably seeing errors in Claude Code. Tell the platform team.",
            )
        case AlertKind.TOKEN_MANY_NETWORKS:
            return AlertText(
                f"A sign-in for {builder} ({team}) was used from {details.get('networks', 0)} "
                "networks",
                f"One computer's builder token was used from {details.get('networks', 0)} "
                f"different networks within {details.get('window_minutes', 10)} minutes. It "
                "may have been shared outside the team.",
                "Check with the builder. From the console you can pause their AI access or "
                "sign that computer out.",
            )
        case AlertKind.TOKEN_BURST:
            return AlertText(
                f"A sign-in for {builder} ({team}) sent a burst of requests",
                f"One computer's builder token sent {details.get('requests', 0)} AI requests "
                f"within {details.get('window_seconds', 60)} seconds, far more than one person "
                "usually does.",
                "Check with the builder. From the console you can pause their AI access or "
                "sign that computer out.",
            )
