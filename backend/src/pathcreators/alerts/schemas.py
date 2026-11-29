"""API shapes for /api/alerts (E12.S3). No shape carries a webhook URL, a network address or a
token: the URL goes in (``WebhookIn``) and never comes out."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, SecretStr

from pathcreators.alerts.models import AlertKind


class AlertOut(BaseModel):
    id: uuid.UUID
    kind: AlertKind
    subject: str = Field(description="What it is about: a team, an upstream, a sign-in, gateway")
    team_id: uuid.UUID | None
    team_name: str | None
    headline: str
    detail: str
    next_step: str
    active: bool = Field(description="The problem is still there now")
    fired_at: datetime
    cleared_at: datetime | None
    fire_count: int = Field(description="How many times it has crossed its threshold")
    platform: bool = Field(
        description="About the shared platform (an AI upstream), not this event alone"
    )
    sent: bool = Field(description="The last crossing was emailed (and posted to chat)")
    suppressed_reason: str | None = Field(
        description="Why it hasn't been sent yet: cooldown, event_limit or superseded (it is "
        "sent once the limit allows, while it still fires)"
    )


class TokenFlagOut(BaseModel):
    """A builder sign-in (one computer's builder token) that looks misused."""

    alert_id: uuid.UUID
    kind: AlertKind
    active: bool
    fired_at: datetime
    token_id: uuid.UUID
    team_id: uuid.UUID | None
    team_name: str | None
    builder_user_id: uuid.UUID | None
    builder_name: str | None
    device_name: str | None
    networks: int | None = Field(description="Distinct networks seen in the window")
    requests: int | None
    signed_out: bool = Field(description="The sign-in has been revoked")
    builder_paused: bool = Field(description="The builder's AI access is suspended (GW-08)")


class WebhookOut(BaseModel):
    configured: bool
    set_at: datetime | None


class EventAlertsOut(BaseModel):
    event_id: uuid.UUID
    generated_at: datetime
    webhook: WebhookOut
    alerts: list[AlertOut] = Field(description="Active first, then the last 24 hours")
    token_flags: list[TokenFlagOut]


class WebhookIn(BaseModel):
    url: SecretStr = Field(description="A Slack-compatible incoming webhook URL (https)")


class WebhookTestOut(BaseModel):
    sent: bool


class RevokeOut(BaseModel):
    signed_out: bool
    changed: bool
